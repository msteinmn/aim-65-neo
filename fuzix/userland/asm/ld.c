/*
 *	Ld symbol loading support. For the moment we don't do anything clever
 *	to avoid memory wastage.
 *
 *	Theory of operation
 *
 *	We scan the header and load the symbols (non debug) for each object
 *	We then compute the total size of each segment
 *	We calculate the base address of each object file code/data/bss
 *	We write a dummy executable header
 *	We relocate each object code and write all the code to the file
 *	We do the same with the data
 *	We set up the header and bss sizes
 *	We write out symbols (optional)
 *	We write the header back
 *
 *	The relocation can be one of three forms eventually
 *	ld -r:
 *		We write the entire object out as one .o file with all the
 *		internal references resolved and all the symbols adjusted
 *		versus that. Undefined symbols are allowed and carried over
 *	a.out (or similar format)
 *		We resolve the entire object as above but write out with a
 *		binary header. No undefined symbols are allowed
 *	bin:
 *		We resolve the entire object and perform all relocations
 *		to generate a binary with a fixed load address. No undefined
 *		symbols or relocations are left
 *
 *	There are a few things not yet addressed
 *	1.	For speed libraries can start with an _RANLIB ar file node which
 *		is an index of all the symbols by library module for speed.
 *	2.	Testing bigendian support.
 *	3.	Banked binaries (segments 5-7 ?).
 *	4.	Use typedefs and the like to support 32bit as well as 16bit
 *		addresses when built on bigger machines..
 */

#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <getopt.h>
#include <ctype.h>
#include <sys/stat.h>

#include "obj.h"
#include "ld.h"
#include "ar.h"				/* Pick up our ar.h just in case the
					   compiling OS has a weird ar.h */

static char *arg0;			/* Command name */
static struct object *processing;	/* Object being processed */
static const char *libentry;		/* Library entry name if relevant */
static struct object *objects, *otail;	/* List of objects */
static struct symbol *symhash[NHASH];	/* Symbol has tables */
static uint32_t base[OSEG];		/* Base of each segment (24-bit capable) */
static uint16_t size[OSEG];		/* Size of each segment */
static uint16_t align = 1;		/* Alignment */
static uint16_t baseset[OSEG];		/* Did the user force this one */
#define LD_RELOC	0		/* Output a relocatable binary stream */
#define LD_RFLAG	1		/* Output an object module */
#define LD_ABSOLUTE	2		/* Output a linked binary */
#define LD_FUZIX	3		/* Output a legacy flat Fuzix binary */
#define LD_NEO		4		/* Output an AIM-65 NEO 0x80A8 + 0x5243 binary */
#ifdef TARGET_6502
static uint8_t ldmode = LD_NEO;		/* Default to runnable NEO 0x80A8 */
#else
static uint8_t ldmode = LD_FUZIX;	/* Operating mode */
#endif
struct neo_reloc_rec {
	uint8_t banks;			/* (src_lb << 4) | dst_lb */
	uint16_t off;			/* 16-bit offset within src_lb */
};
static struct neo_reloc_rec *neo_relocs;
static uint16_t neo_reloc_cap;
static uint16_t neo_reloc_count;
static uint8_t neo_code_extra;		/* Extra loaded banks 1..4 (MB81) */
static uint8_t neo_ram_extra;		/* Extra pure-RAM heap banks (-R n) */
static uint8_t neo_is_mb;		/* 1 if emitting MB81 (0x424D) */
static uint8_t rawstream;		/* Outputting raw or quoted ? */

static uint8_t split_id;		/* True if code and data both zero based */
static uint8_t arch;			/* Architecture */
static uint16_t arch_flags;		/* Architecture specific flags */
static uint8_t verbose;			/* Verbose reporting */
static int err;				/* Error tracking */
static int dbgsyms = 1;			/* Set to dumb debug symbols */
static int strip = 0;			/* Set to strip symbols */
static int obj_flags = -1;		/* Object module flags for compat */
static const char *mapname;		/* Name of map file to write */
static const char *outname;		/* Name of output file */
static uint32_t dot;			/* Working address as we link */

static unsigned progress;		/* Did we make forward progress ?
					   Used while library linking */
static const char *segmentorder = "CLDBX";	/* Segment default order */

/*
 *	Report an error, and if possible give the object or library that
 *	we were processing.
 */
static void warning(const char *p)
{
	if (processing)
		fprintf(stderr, "While processing: %s", processing->path);
	if (libentry)
		fprintf(stderr, "(%.16s)", libentry);
	fputc('\n', stderr);
	fputs(p, stderr);
	fputc('\n', stderr);
	err |= 2;
}

static void error(const char *p)
{
	warning(p);
	exit(err);
}

/*
 *	Standard routines wrapped with error exit tests
 */
static void *xmalloc(size_t s)
{
	void *p = malloc(s);
	if (p == NULL)
		error("out of memory");
	return p;
}

/*
 *	Optimized disk I/O for library scanning
 */

static uint8_t iobuf[512];
static uint8_t *ioptr;
static unsigned ioblock;
static unsigned iopos;
static unsigned iolen;
static int iofd;

static void io_close(void)
{
	close(iofd);
	iofd = -1;
}

static unsigned io_get(unsigned block)
{
	if (block != ioblock + 1 && lseek(iofd, ((off_t)block) << 9, 0L) < 0) {
		perror("lseek");
		exit(err | 1);
	}
//	printf("io_get: seek to %lx\n", (off_t)(block << 9));
	ioblock = block;
	iolen = read(iofd, iobuf, 512);
	if (iolen == -1) {
		perror("read");
		exit(err | 1);
	}
	iopos = 0;
	ioptr = iobuf;
/* 	printf("io_get read block %d iolen now %d\n", block, iolen); */
	return iolen;
}

static int io_lseek(off_t pos)
{
	unsigned block = pos >> 9;
	if (block != ioblock)
		io_get(block);
	iopos = pos & 511;
	ioptr = iobuf + iopos;
	if (iopos > iolen)
		return -1;
/*	printf("io_lseek %lx, block %d pos %d len %d\n",
		pos, ioblock, iopos, iolen); */
	return 0;
}

static off_t io_getpos(void)
{
	return (((off_t)ioblock) << 9) | iopos;
}

static int io_read(void *bufp, unsigned len)
{
	unsigned left = iolen - iopos;
	uint8_t *buf = bufp;
	unsigned n;
	unsigned bytes = 0;

	while(len) {
/*		printf("len %d, left %d, ptr %p, iopos %d iolen %d\n",
			len, left, ioptr, iopos, iolen); 
		if (ioptr != iobuf + iopos) {
			fprintf(stderr, "Botch %p %p\n",
				ioptr, iobuf + iopos);
			exit(1);
		} */
		n = len;
		if (n > left)
			n = left;
		if (n) {
			memcpy(buf, ioptr, n);
			ioptr += n;
			iopos += n;
			len -= n;
			bytes += n;
			buf += n;
		}
		if (len) {
			if (io_get(ioblock + 1) == 0)
				break;
			left = iolen;
		}
	}
/*	printf("io_read %d\n", bytes); */
	return bytes;
}

static unsigned io_read16(void)
{
	uint8_t p[2];
	io_read(p, 2);
	return (p[1] << 8) | p[0];
}

/* Our embedded relocs make this a hot path so optimize it. We may
   want a helper that hands back blocks until the reloc marker ? */

static unsigned io_readb(uint8_t *ch)
{
	if (iopos < iolen) {
		iopos++;
		*ch = *ioptr++;
		return 1;
	} else
		return io_read(ch, 1);
}

static int io_open(const char *path)
{
	iofd = open(path, O_RDONLY);
	ioblock = 0xFFFF;	/* Force a re-read */
	if (iofd == -1 || io_lseek(0)) {
		perror(path);
		exit(err | 1);
	}
/*	printf("opened %s\n", path); */
	return iofd;
}

static FILE *xfopen(const char *path, const char *mode)
{
	FILE *fp = fopen(path, mode);
	if (fp == NULL) {
		perror(path);
		exit(err | 1);
	}
	return fp;
}

static void xfclose(FILE *fp)
{
	if (fclose(fp)) {
		perror("fclose");
		exit(err | 1);
	}
}

static void xfseek(FILE *fp, off_t pos)
{
	if (fseek(fp, pos, SEEK_SET) < 0) {
		perror("fseek");
		exit(err | 1);
	}
}

static uint32_t xstrtoul(const char *p)
{
	char *r;
	unsigned long x = strtoul(p, &r, 0);
	if (r == p) {
		fprintf(stderr, "'%s' is not a valid numeric constant.\n", p);
		exit(1);
	}
	if (x > 0xFFFFFFUL) {
		fprintf(stderr, "'%s' is not in the range 0-0xFFFFFF.\n", p);
		exit(1);
	}
	return (uint32_t)x;
}

/*
 *	Manage the linked list of object files and object modules within
 *	libraries that we have seen.
 */
static struct object *new_object(void)
{
	struct object *o = xmalloc(sizeof(struct object));
	o->next = NULL;
	o->syment = NULL;
	return o;
}

static void insert_object(struct object *o)
{
	if (otail)
		otail->next = o;
	else
		objects = o;
	otail = o;
}

static void free_object(struct object *o)
{
	if (o->syment)
		free(o->syment);
	if (o->oh)
		free(o->oh);
	free(o);
}

/*
 *	Add a symbol to our symbol tables as we discover it. Log the
 *	fact if tracing.
 */
struct symbol *new_symbol(const char *name, int hash)
{
	struct symbol *s = xmalloc(sizeof(struct symbol));
	strncpy(s->name, name, NAMELEN);
	s->next = symhash[hash];
	symhash[hash] = s;
	if (verbose)
		printf("+%.*s\n", NAMELEN, name);
	return s;
}

/*
 *	Find a symbol in a given has table	
 */
struct symbol *find_symbol(const char *name, int hash)
{
	struct symbol *s = symhash[hash];
	while (s) {
		if (strncmp(s->name, name, NAMELEN) == 0)
			return s;
		s = s->next;
	}
	return NULL;
}

/*
 *	A simple but adequate hashing algorithm. A better one would
 *	be worth it for performance.
 */
static uint8_t hash_symbol(const char *name)
{
	int hash = 0;
	uint8_t n = 0;

	while(*name && n++ < NAMELEN)
		hash += *name++;
	return (hash&(NHASH-1));
}

/*
 *	Check if a symbol name is known but undefined. We use this to decide
 *	whether to incorporate a library module
 */
static int is_undefined(const char *name)
{
	int hash = hash_symbol(name);
	struct symbol *s = find_symbol(name, hash);
	if (s == NULL || !(s->type & S_UNKNOWN))
		return 0;
	/* This is a symbol we need */
	progress++;
	return 1;
}

/*
 *	Check that two versions of a symbol are compatible.
 */
static void segment_mismatch(struct symbol *s, uint8_t type2)
{
	uint8_t seg1 = s->type & S_SEGMENT;
	uint8_t seg2 = type2 & S_SEGMENT;

	/* Matching */
	if (seg1 == seg2)
		return;
	/* Existing entry was 'anything'. Co-erce to definition */
	if (seg1 == S_ANY) {
		s->type &= ~S_SEGMENT;
		s->type |= seg2;
		return;
	}
	/* Regardless of the claimed type, an absolute definition fulfills
	   any need. */
	if (seg2 == ABSOLUTE || seg2 == S_ANY)
		return;
	fprintf(stderr, "Segment mismatch for symbol '%.*s'.\n", NAMELEN, s->name);
	fprintf(stderr, "Want segment %d but constrained to %d.\n",
		seg2, seg1);
	err |= 2;
}

/*
 *	We have learned about a new symbol. Find the symbol if it exists, or
 *	create it if not. Do the necessary work to promote unknown symbols
 *	to known and also to ensure we don't have multiple incompatible
 *	definitions or have incompatible definition and requirement.
 */
static struct symbol *find_alloc_symbol(struct object *o, uint8_t type, const char *id, uint32_t value)
{
	uint8_t hash = hash_symbol(id);
	struct symbol *s = find_symbol(id, hash);

	if (s == NULL) {
		s = new_symbol(id, hash);
		s->type = type;
/*FIXME         strlcpy(s->name, id, NAMELEN); */
		strncpy(s->name, id, NAMELEN);
		s->value = value;
		if (!(type & S_UNKNOWN))
			s->definedby = o;
		else
			s->definedby = NULL;
		return s;
	}
	/* Already exists. See what is going on */
	if (type & S_UNKNOWN) {
		/* We are an external reference to a symbol. No work needed */
		segment_mismatch(s, type);
		return s;
	}
	if (s->type & S_UNKNOWN) {
		/* We are referencing a symbol that was previously unknown but which
		   we define. Fill in the details */
		segment_mismatch(s, type);
		s->type = (s->type & ~S_UNKNOWN) | (type & S_PUBLIC);
		s->value = value;
		s->definedby = o;
		return s;
	}
	/* Two definitions.. usually bad but allow identical duplicate absolutes */
	if (((s->type | type) & S_SEGMENT) != ABSOLUTE || s->value != value) {
		const char *f1 = (s->definedby && s->definedby->path) ? s->definedby->path : "<internal>";
		const char *f2 = (o && o->path) ? o->path : "<internal>";
		fprintf(stderr, "%.*s: multiply defined (first in %s, again in %s).\n",
			NAMELEN, id, f1, f2);
		err |= 1;
	}
	/* Duplicate absolutes - just keep current entry */
	return s;
}

/*
 *	Add the internal symbols indicating where the segments start and
 *	end.
 */
static void insert_internal_symbol(const char *name, int seg, uint32_t val)
{
	if (seg == -1)
		find_alloc_symbol(NULL, S_ANY | S_UNKNOWN, name, 0);
	else
		find_alloc_symbol(NULL, seg | S_PUBLIC, name, val);
}

/*
 *	Number the symbols that we will write out in the order they will
 *	appear in the output file. We don't care about the mode too much.
 *	In valid reloc mode we won't have any S_UNKNOWN symbols anyway
 */
static void renumber_symbols(void)
{
	static int sym = 0;
	struct symbol *s;
	int i;
	for (i = 0; i < NHASH; i++)
		for (s = symhash[i]; s != NULL; s=s->next)
			if (s->type & (S_PUBLIC|S_UNKNOWN))
				s->number = sym++;
}

/* Write the symbols to the output file */
static void write_symbols(FILE *fp)
{
	struct symbol *s;
	int i;
	for (i = 0; i < NHASH; i++) {
		for (s = symhash[i]; s != NULL; s=s->next) {
			if (ldmode == LD_RFLAG && !(s->type & (S_PUBLIC | S_UNKNOWN)))
				continue;
			fputc(s->type, fp);
			fwrite(s->name, NAMELEN, 1, fp);
			fputc(s->value, fp);
			fputc(s->value >> 8, fp);
		}
	}
}

/*
 *	TODO: Fold all these symbol table walks into a helper
 */

/*
 *	Print a symbol for the map file
 */
static void print_symbol(struct symbol *s, FILE *fp)
{
	char c;
	if (s->type & S_UNKNOWN)
		c = 'U';
	else {
		c = "ACDBZXSLsb123456789EFGHIJ?????PU"[s->type & S_SEGMENT];
		if (s->type & S_PUBLIC)
			c = toupper(c);
	}
	fprintf(fp, "%06lX %c %.*s\n", (unsigned long)s->value, c, NAMELEN, s->name);
}

/*
 *	Walk the symbol table generating a map file as we go
 */

static void write_neo_headroom(FILE *fp)
{
	if (ldmode != LD_NEO)
		return;
	{
		uint32_t b0_end = base[BSS] + size[BSS];
		uint32_t lim = 0x01F000UL;
		long free_b = (long)lim - (long)b0_end;
		fprintf(fp, "; NEO Bank 0: code=%u data=%u bss=%u end=$%04lX headroom=%ld bytes (limit $F000)\n",
			(unsigned)size[CODE], (unsigned)size[DATA], (unsigned)size[BSS],
			(unsigned long)(b0_end & 0xFFFFUL), free_b);
		if (neo_is_mb)
			fprintf(fp, "; NEO MB81: code_extra=%u ram_extra=%u relocs=%u (fork cache cap 1344)\n",
				(unsigned)neo_code_extra, (unsigned)neo_ram_extra, (unsigned)neo_reloc_cap);
	}
}

static void write_map_file(FILE *fp)
{
	struct symbol *s;
	int i;
	write_neo_headroom(fp);
	for (i = 0; i < NHASH; i++) {
		for (s = symhash[i]; s != NULL; s=s->next)
			print_symbol(s, fp);
	}
}

/*
 *	Check that the newly discovered object file is the same format
 *	as the existing one. Also check for big endian as we don't yet
 *	support that (although we are close).
 */
static void compatible_obj(struct objhdr *oh)
{
	if (obj_flags != -1 && oh->o_flags != obj_flags) {
		fprintf(stderr, "Mixed object types not supported.\n");
		exit(1);
	}
	obj_flags = oh->o_flags;
}

/*
 *	See if we already merged an object module. With a library we
 *	scan mutiple times but we don't import the same module twice
 */

static int have_object(off_t pos, const char *name)
{
	struct object *o = objects;
	while(o) {
		if (o->off == pos && strcmp(name, o->path) == 0)
			return 1;
		o = o->next;
	}
	return 0;
}

static unsigned get_object(struct object *o)
{
	o->oh = xmalloc(sizeof(struct objhdr));
	io_lseek(o->off);
	return io_read(o->oh, sizeof(struct objhdr));
}

static void put_object(struct object *o)
{
	if (o->oh)
		free(o->oh);
	o->oh = NULL;
}

/*
 *	Open an object file and seek to the right location in case it is
 *	a library module.
 */
static void openobject(struct object *o)
{
	io_open(o->path);
	get_object(o);
}


/*
 *	Load a new object file. The off argument allows us to load an
 *	object module out of a library by giving the library file handle
 *	and the byte offset into it.
 *
 *	Do all the error reporting and processing needed to incorporate
 *	the module, and load and add all the symbols.
 */
static struct object *load_object(off_t off, int lib, const char *path)
{
	int i;
	uint8_t type;
	char name[NAMELEN + 1];
	struct object *o = new_object();
	struct symbol **sp;
	int32_t nsym;
	uint16_t value;

	o->path = path;
	o->off = off;
	processing = o;	/* For error reporting */

	if (get_object(o) != sizeof(struct objhdr) || o->oh->o_magic != MAGIC_OBJ || o->oh->o_symbase == 0) {
		/* A library may contain other things, just ignore them */
		if (lib) {
			free_object(o);
			processing = NULL;
			return NULL;
		}
		else	/* But an object file must be valid */
			error("bad object file");
	}
	compatible_obj(o->oh);
	/* Load up the symbols */
	nsym = (o->oh->o_dbgbase - o->oh->o_symbase) / S_ENTRYSIZE;
	if (nsym < 0 || nsym > 32767L)
		error("bad object file");
	/* Allocate the symbol entries */
	o->syment = (struct symbol **) xmalloc(sizeof(struct symbol *) * nsym);
	o->nsym = nsym;
restart:
	io_lseek(off + o->oh->o_symbase);
	sp = o->syment;
	for (i = 0; i < (int)nsym; i++) {
		io_readb(&type);
		io_read(name, NAMELEN);
		name[NAMELEN] = 0;
		value = io_read16();	/* Little endian */
		if (!(type & S_UNKNOWN) && (type & S_SEGMENT) >= OSEG) {
			fprintf(stderr, "Symbol %s\n", name);
			if ((type & S_SEGMENT) == UNKNOWN)
				error("exported but undefined");
			else
				error("bad symbol");
		}
		/* In library mode we look for a symbol that means we will load
		   this object - and then restart wih lib = 0 */
		if (lib) {
			if (!(type & S_UNKNOWN) && is_undefined(name)) {
				if (verbose)
					printf("importing for '%s'\n", name);
				lib = 0;
				goto restart;
			}
		} else
			*sp++ = find_alloc_symbol(o, type, name, value);
	}
	/* If we get here with lib set then this was a library module we didn't
	   in fact require */
	if (lib) {
		free_object(o);
		processing = NULL;
		return NULL;
	}
	insert_object(o);
	/* Make sure all the files are the same architeture */
	if (arch) {
		if (o->oh->o_arch != arch)
			error("wrong architecture");
	} else
		arch = o->oh->o_arch;
	/* The CPU features required is the sum of all the flags in the objects */
	arch_flags |= o->oh->o_cpuflags;
	processing = NULL;
	put_object(o);
	return o;
}

/*
 *	Helper for layout computation. Add one segment after another
 *	ane ensure it fits. If a segment base is hand set don't touch it
 */

static void append_segment(int a, int b)
{
	if (baseset[a])
		return;
	base[a] = ((base[b] + size[b] + align - 1UL) / align) * align;
	if (base[a] < base[b] || ((base[a] ^ base[b]) & 0xFF0000UL))
		error("image too large");
}

static char segnames[] = "CDBZXSLsb";

static void order_segments(void)
{
	const char *s = segmentorder;
	unsigned last = 0xFF;
	unsigned n;

	while(*s) {
		char *p = strchr(segnames, *s);
		if (p == NULL) {
			fprintf(stderr, "Unknown segment '%c'.\n", *s);
			error("invalid segment order");
		}
		n = p - segnames + 1;
		if (!baseset[n]) {
			if (last != 0xFF)
				append_segment(n, last);
		}
		last = n;
		s++;
	}
}

/*
 *	Once all the objects are loaded this function walks the list and
 *	assigns each object file a base address for each segment. We do
 *	this by walking the list once to find the total size of code/data/bss
 *	and then a second time to set the offsets.
 */
static void set_segment_bases(void)
{
	struct object *o;
	uint32_t pos[OSEG];
	int i;

	/* We are doing a simple model here without split I/D for now */
	for (i = 1; i < OSEG; i++)
		size[i] = 0;
	/* Now run through once computing the basic size of each segment */
	for (o = objects; o != NULL; o = o->next) {
		openobject(o);
		if (verbose)
			printf("%s:\n", o->path);
		for (i = 1; i < OSEG; i++) {
			if (verbose)
				printf("\t%c : %04X\n",
					"ACDBZXSLsb123456789EFGHIJ?????PU"[i], o->oh->o_size[i]);
			size[i] += o->oh->o_size[i];
			if (size[i] < o->oh->o_size[i])
				error("segment too large");
		}
		put_object(o);
		io_close();
	}

	if (verbose) {
		for (i = 1; i < 7; i++)
			printf("Segment %c Size %04X\n", "ACDBZXc"[i], size[i]);
	}
	/* We now know where to put the binary */
	if (ldmode == LD_RELOC) {
		/* Creating a binary - put the segments together */
		if (split_id && !baseset[2]) {
			base[2] = 0;
			baseset[2] = 1;
		}
	}
	if (ldmode != LD_RFLAG)
		order_segments();

	if (ldmode == LD_NEO) {
		uint32_t data_end = base[DATA] + size[DATA];
		uint8_t lb;
		neo_code_extra = 0;
		for (lb = 1; lb <= 15; lb++) {
			int bseg = BANK1 + lb - 1;
			if (size[bseg] > 0) {
				neo_code_extra = lb;
				if (size[bseg] > 0xFFF0U)
					error("MB81 extra bank exceeds 0xFFF0");
			}
			base[bseg] = ((uint32_t)(1 + lb) << 16);
		}
		neo_is_mb = (neo_code_extra > 0 || neo_ram_extra > 0) ? 1 : 0;
		if (!baseset[BSS]) {
			if (neo_is_mb) {
				base[BSS] = (data_end + 1UL) & ~1UL;
			} else {
				uint32_t tr_bytes = (uint32_t)neo_reloc_cap * 2UL + 6UL;
				base[BSS] = (data_end + tr_bytes + 1UL) & ~1UL;
			}
		}
		if (verbose)
			write_neo_headroom(stdout);
		if (base[BSS] < data_end || base[BSS] + size[BSS] > 0x01F000UL)
			error("NEO image exceeds 0xF000");
	}

	if (ldmode != LD_RFLAG) {
		/* ZP if any is assumed to be set on input */
		if (base[3] < base[2] || base[3] + size[3] < base[3] ||
		    ((base[3] + size[3]) > ((base[3] & 0xFF0000UL) + 0x10000UL)))
			error("image too large");
		/* Whoopee it fits */
		/* Insert the linker symbols */
		/* FIXME: symbols for all OSEG segments */
		insert_internal_symbol("__code", CODE, 0);
		insert_internal_symbol("__data", DATA, 0);
		insert_internal_symbol("__bss", BSS, 0);
		insert_internal_symbol("__literal", LITERAL, 0);
		insert_internal_symbol("__end", BSS, size[3]);
		insert_internal_symbol("__zp", ZP, 0);
		insert_internal_symbol("__discard", DISCARD, 0);
		insert_internal_symbol("__common", COMMON, 0);
		insert_internal_symbol("__buffers", BUFFERS, 0);
		insert_internal_symbol("__commondata", COMMONDATA, 0);
		insert_internal_symbol("__code_size", ABSOLUTE, size[CODE]);
		insert_internal_symbol("__data_size", ABSOLUTE, size[DATA]);
		insert_internal_symbol("__bss_size", ABSOLUTE, size[BSS]);
		insert_internal_symbol("__literal_size", ABSOLUTE, size[LITERAL]);
		insert_internal_symbol("__zp_size", ABSOLUTE, size[ZP]);
		insert_internal_symbol("__discard_size", ABSOLUTE, size[DISCARD]);
		insert_internal_symbol("__common_size", ABSOLUTE, size[COMMON]);
		insert_internal_symbol("__buffers_size", ABSOLUTE, size[BUFFERS]);
		insert_internal_symbol("__commondata_size", ABSOLUTE, size[COMMONDATA]);
	}
	/* Now set the base of each object appropriately */
	memcpy(&pos, &base, sizeof(pos));
	for (o = objects; o != NULL; o = o->next) {
		openobject(o);
		o->base[0] = 0;
		for (i = 1; i < OSEG; i++) {
			o->base[i] = pos[i];
			pos[i] += o->oh->o_size[i];
		}
		put_object(o);
		io_close();
	}
	/* At this point we have correctly relocated the base for each object. What
	   we have yet to do is to relocate the symbols. Internal symbols are always
	   created as absolute with no definedby */
	for (i = 0; i < NHASH; i++) {
		struct symbol *s = symhash[i];
		while (s != NULL) {
			uint8_t seg = s->type & S_SEGMENT;
			/* base will be 0 for absolute */
			if (s->definedby)
				s->value += s->definedby->base[seg];
			else
				s->value += base[seg];
			/* FIXME: check overflow */
			s = s->next;
		}
	}
	/* We now know all the base addresses and all the symbol values are
	   corrected. Everything needed for relocation is present */
}

/*
 *	Write a target byte with correct quoting if needed
 *
 *	We quote if we are outputing a new link binary (ld -r), or a
 *	relocatable.
 */

static void target_pquoteb(uint8_t v, FILE *op)
{
	if (v == REL_ESC && !rawstream) {
		fputc(v, op);
		fputc(REL_REL, op);
	} else
		fputc(v, op);
}

/*
 *	Write a word to the target in the correct endianness
 */
static void target_put(struct object *o, uint32_t value, uint16_t size, FILE *op)
{
	if (size == 1) {
		fputc((uint8_t)value, op);
	} else if (size == 3) {
		if (o->oh->o_flags & OF_BIGENDIAN) {
			fputc((uint8_t)(value >> 16), op);
			fputc((uint8_t)(value >> 8), op);
			fputc((uint8_t)value, op);
		} else {
			fputc((uint8_t)value, op);
			fputc((uint8_t)(value >> 8), op);
			fputc((uint8_t)(value >> 16), op);
		}
	} else {
		if (o->oh->o_flags & OF_BIGENDIAN) {
			fputc((uint8_t)(value >> 8), op);
			fputc((uint8_t)value, op);
		} else {
			fputc((uint8_t)value, op);
			fputc((uint8_t)(value >> 8), op);
		}
	}
}

static void target_put_quoted(struct object *o, uint32_t value, uint16_t size, FILE *op)
{
	if (size == 1) {
		target_pquoteb((uint8_t)value, op);
	} else if (size == 3) {
		if (o->oh->o_flags & OF_BIGENDIAN) {
			target_pquoteb((uint8_t)(value >> 16), op);
			target_pquoteb((uint8_t)(value >> 8), op);
			target_pquoteb((uint8_t)value, op);
		} else {
			target_pquoteb((uint8_t)value, op);
			target_pquoteb((uint8_t)(value >> 8), op);
			target_pquoteb((uint8_t)(value >> 16), op);
		}
	} else {
		if (o->oh->o_flags & OF_BIGENDIAN) {
			target_pquoteb((uint8_t)(value >> 8), op);
			target_pquoteb((uint8_t)value, op);
		} else {
			target_pquoteb((uint8_t)value, op);
			target_pquoteb((uint8_t)(value >> 8), op);
		}
	}
}

static uint8_t target_pgetb(void)
{
	uint8_t c;
	if (io_readb(&c) == 0)
		error("unexpected EOF");
	return c;
}

static uint32_t target_get(struct object *o, uint16_t size)
{
	uint32_t b0, b1, b2;
	if (size == 1)
		return target_pgetb();
	if (size == 3) {
		b0 = target_pgetb();
		b1 = target_pgetb();
		b2 = target_pgetb();
		if (o->oh->o_flags & OF_BIGENDIAN)
			return (b0 << 16) | (b1 << 8) | b2;
		return b0 | (b1 << 8) | (b2 << 16);
	}
	b0 = target_pgetb();
	b1 = target_pgetb();
	if (o->oh->o_flags & OF_BIGENDIAN)
		return (b0 << 8) | b1;
	return b0 | (b1 << 8);
}

static uint8_t seg_to_lb(int seg)
{
	if (seg >= BANK1 && seg <= BANK15)
		return (uint8_t)(seg - BANK1 + 1);
	return 0;
}

static void neo_record_reloc(int src_seg, int dst_seg, uint32_t addr)
{
	if (neo_reloc_count >= neo_reloc_cap)
		error("NEO reloc table overflow");
	neo_relocs[neo_reloc_count].banks = (uint8_t)((seg_to_lb(src_seg) << 4) | seg_to_lb(dst_seg));
	neo_relocs[neo_reloc_count].off = (uint16_t)(addr & 0xFFFFU);
	neo_reloc_count++;
}

static void count_neo_stream(struct object *o, int seg)
{
	uint8_t code;
	processing = o;
	while (io_readb(&code) == 1) {
		uint8_t high = 0, bank = 0, sz, optype;
		if (code != REL_ESC)
			continue;
		io_readb(&code);
		if (code == REL_EOF) {
			processing = NULL;
			return;
		}
		if (code == REL_REL)
			continue;
		if (code == REL_ORG) {
			io_read16();
			continue;
		}
		if (code == REL_OVERFLOW)
			io_readb(&code);
		if (code == REL_HIGH) {
			high = 1;
			io_readb(&code);
		} else if (code == REL_BANK) {
			bank = 1;
			io_readb(&code);
		}
		sz = ((code & S_SIZE) >> 4) + 1;
		if (code & REL_SIMPLE) {
			uint8_t rseg = REL_SIMPLE_SEG(code);
			target_get(o, sz);
			if (!high && (bank || sz == 3) && rseg != ABSOLUTE && rseg != ZP)
				neo_reloc_cap++;
			continue;
		}
		optype = code & REL_TYPE;
		if (optype == REL_SYMBOL || optype == REL_PCREL) {
			unsigned symno = io_read16();
			struct symbol *s;
			if (symno >= (unsigned)o->nsym)
				error("invalid reloc sym");
			s = o->syment[symno];
			target_get(o, optype == REL_PCREL ? 2 : sz);
			if (optype == REL_SYMBOL && !high && (bank || sz == 3) &&
			    !(s->type & S_UNKNOWN)) {
				uint8_t sseg = s->type & S_SEGMENT;
				if (sseg != ABSOLUTE && sseg != ZP)
					neo_reloc_cap++;
			}
		} else {
			error("invalid reloc type");
		}
	}
	error("corrupt reloc stream");
}

static void count_neo_relocs(void)
{
	static const uint8_t segs[18] = {
		CODE, LITERAL, DATA,
		BANK1, BANK2, BANK3, BANK4, BANK5, BANK6, BANK7, BANK8,
		BANK9, BANK10, BANK11, BANK12, BANK13, BANK14, BANK15
	};
	struct object *o;
	int k;
	neo_reloc_cap = 0;
	neo_reloc_count = 0;
	for (k = 0; k < 18; k++) {
		for (o = objects; o != NULL; o = o->next) {
			openobject(o);
			io_lseek(o->off + o->oh->o_segbase[segs[k]]);
			count_neo_stream(o, segs[k]);
			put_object(o);
			io_close();
		}
	}
	if (neo_reloc_cap > 0)
		neo_relocs = xmalloc(sizeof(struct neo_reloc_rec) * neo_reloc_cap);
}

/*
 *	Relocate the stream of input from ip to op
 *
 * We support three behaviours
 * LD_ABSOLUTE: all symbols are resolved and the relocation quoting is removed
 * LD_RFLAG: quoting is copied, internal symbols are resovled, externals kept
 * LD_RELOC: a relocation stream is output with no remaining symbol relocations
 *	     and all internal relocations resolved.
 */
static void relocate_stream(struct object *o, int segment, FILE * op)
{
	uint8_t size;
	uint8_t code;
	uint32_t r;
	struct symbol *s;
	uint8_t tmp;

	processing = o;

	while (io_readb(&code) == 1) {
		uint8_t optype;
		uint8_t overflow = 1;
		uint8_t high = 0;
		uint8_t bank = 0;

		/* Unescaped material is just copied over */
		if (code != REL_ESC) {
			fputc(code, op);
			dot++;
			continue;
		}
		io_readb(&code);
		if (code == REL_EOF) {
			processing = NULL;
			return;
		}
		/* Escaped 0xDA byte. Just copy it over, and if in absolute mode
		   remove the REL_REL marker */
		if (code == REL_REL) {
			if (!rawstream) {
				fputc(REL_ESC, op);
				fputc(REL_REL, op);
			} else
				fputc(REL_ESC, op);
			dot++;
			continue;
		}

		if (code == REL_ORG) {
			if (ldmode != LD_ABSOLUTE) {
				fprintf(stderr, "%s: absolute addressing requires '-b'.\n", o->path);
				exit(1);
			}
			if (segment != ABSOLUTE) {
				fprintf(stderr, "%s: cannot set address in non absolute segment.\n", o->path);
				exit(1);
			}
			dot = io_read16();
			xfseek(op, dot);
			continue;
		}
		if (code == REL_OVERFLOW) {
			overflow = 0;
			io_readb(&code);
		}
		if (code == REL_HIGH) {
			high = 1;
			overflow = 0;
			io_readb(&code);
		} else if (code == REL_BANK) {
			bank = 1;
			overflow = 0;
			io_readb(&code);
		}
		/* Relocations */
		size = ((code & S_SIZE) >> 4) + 1;

		/* Simple relocation - adjust versus base of a segment of this object */
		if (code & REL_SIMPLE) {
			uint8_t seg = REL_SIMPLE_SEG(code);
			/* Check entry is valid */
			if (seg == ABSOLUTE || seg >= OSEG || size > 3) {
				fprintf(stderr, "%s invalid reloc %d %d\n",
					o->path, seg, size);
				error("invalid reloc");
			}
			/* If we are not building an absolute then keep the tag */
			if (!rawstream) {
				fputc(REL_ESC, op);
				if (!overflow)
					fputc(REL_OVERFLOW, op);
				if (high)
					fputc(REL_HIGH, op);
				else if (bank)
					fputc(REL_BANK, op);
				fputc(code, op);
			}
			r = target_get(o, size);
			r += o->base[seg];
			if (overflow && (r < o->base[seg] ||
			    (size == 1 && r > 255UL) ||
			    (size == 2 && r > 0xFFFFUL) ||
			    (size == 3 && r > 0xFFFFFFUL))) {
				fprintf(stderr, "%d width relocation offset %lu does not fit.\n", size, (unsigned long)r);
				fprintf(stderr, "relocation failed at 0x%06lX\n", (unsigned long)dot);
				warning("relocation exceeded");
			}
			if (rawstream && bank) {
				if (ldmode == LD_NEO && seg != ABSOLUTE && seg != ZP)
					neo_record_reloc(segment, seg, dot);
				r = (r >> 16) & 0xFFUL;
				size = 1;
			} else if (rawstream && high) {
				r = (r >> 8) & 0xFFUL;
				size = 1;
			} else if (rawstream && size == 3) {
				if (ldmode == LD_NEO && seg != ABSOLUTE && seg != ZP)
					neo_record_reloc(segment, seg, dot + 2UL);
			}
			target_put(o, r, size, op);
			dot += (!rawstream && (high || bank)) ? 1 : size;
			continue;
		}
		optype = code & REL_TYPE;
		/* Symbolic relocations - may be inter-segment and inter-object */
		switch(optype)
		{
			default:
				error("invalid reloc type");
			case REL_SYMBOL:
			case REL_PCREL:
				r = io_read16();
				if (r >= (uint32_t)o->nsym)
					error("invalid reloc sym");
				s = o->syment[r];
				if (s->type & S_UNKNOWN) {
					uint8_t ncopy = (optype == REL_PCREL) ? 2 : size;
					if (ldmode != LD_RFLAG) {
						if (processing)
							fprintf(stderr, "%s: Unknown symbol '%.*s'.\n", o->path, NAMELEN, s->name);
						err |= 1;
					}
					if (!rawstream) {
						fputc(REL_ESC, op);
						if (!overflow)
							fputc(REL_OVERFLOW, op);
						if (high)
							fputc(REL_HIGH, op);
						else if (bank)
							fputc(REL_BANK, op);
						fputc(code, op);
						fputc(s->number, op);
						fputc(s->number >> 8, op);
					}
					while (ncopy--) {
						io_readb(&tmp);
						fputc(tmp, op);
					}
					dot += (high || bank) ? 1 : size;
					break;
				} else {
					uint8_t sseg = s->type & S_SEGMENT;
					r = target_get(o, optype == REL_PCREL ? 2 : size);
					r += s->value;
					if (optype == REL_PCREL) {
						int32_t off = (int32_t)r;
						if (obj_flags & OF_WORDMACHINE)
							off -= (int32_t)(dot / 2UL);
						else
							off -= (int32_t)dot;
						if (overflow && size == 1 && (off < -128L || off > 127L))
							error("byte relocation exceeded");
						r = (uint32_t)off;
					} else {
						if (overflow && (r < s->value ||
						    (size == 1 && r > 255UL) ||
						    (size == 2 && r > 0xFFFFUL) ||
						    (size == 3 && r > 0xFFFFFFUL))) {
							fprintf(stderr, "width %d relocation offset %lu, %lu, %lu does not fit.\n",
								size, (unsigned long)(r - s->value), (unsigned long)s->value, (unsigned long)r);
							error("relocation exceeded");
						}
					}
					if (!rawstream) {
						if (optype != REL_PCREL && sseg != ABSOLUTE) {
							fputc(REL_ESC, op);
							if (!overflow)
								fputc(REL_OVERFLOW, op);
							if (high)
								fputc(REL_HIGH, op);
							else if (bank)
								fputc(REL_BANK, op);
							fputc(REL_SIMPLE_ENCODE((size - 1) << 4, sseg), op);
							target_put(o, r, size, op);
							dot += (high || bank) ? 1 : size;
						} else {
							if (bank) {
								r = (r >> 16) & 0xFFUL;
								size = 1;
							} else if (high) {
								r = (r >> 8) & 0xFFUL;
								size = 1;
							}
							target_put_quoted(o, r, size, op);
							dot += size;
						}
						break;
					}
					if (bank) {
						if (ldmode == LD_NEO && optype == REL_SYMBOL && sseg != ABSOLUTE && sseg != ZP)
							neo_record_reloc(segment, sseg, dot);
						r = (r >> 16) & 0xFFUL;
						size = 1;
					} else if (high) {
						r = (r >> 8) & 0xFFUL;
						size = 1;
					} else if (size == 3) {
						if (ldmode == LD_NEO && optype == REL_SYMBOL && sseg != ABSOLUTE && sseg != ZP)
							neo_record_reloc(segment, sseg, dot + 2UL);
					}
					target_put(o, r, size, op);
					dot += size;
				}
				break;
		}
	}
	error("corrupt reloc stream");
}

/*
 *	Write out all the segments of the output file with any needed
 *	relocations performed. We write out the code and data segments but
 *	BSS and ZP must always be zero filled so do not need writing.
 */
static void write_stream(FILE * op, int seg)
{
	struct object *o = objects;

	while (o != NULL) {
		openobject(o);	/* So we can hide library gloop */
		if (verbose)
			printf("Writing %s#%ld:%d\n", o->path, (long)o->off, seg);
		io_lseek(o->off + o->oh->o_segbase[seg]);
		if (verbose)
			printf("%s:Segment %d file seek base %lu\n",
				o->path,
				seg, (unsigned long)o->oh->o_segbase[seg]);
		dot = o->base[seg];
		if (ldmode == LD_NEO && seg < BANK1)
			xfseek(op, 16L + (long)(dot - base[CODE]));
		else if (ldmode == LD_FUZIX)
			xfseek(op, (long)(dot - base[1]));
		else if (ldmode == LD_ABSOLUTE)
			xfseek(op, (long)dot);
		relocate_stream(o, seg, op);
		put_object(o);
		io_close();
		o = o->next;
	}
	if (!rawstream) {
		fputc(REL_ESC, op);
		fputc(REL_EOF, op);
	}
}

/*
 *	Write out the target file including any necessary headers if we are
 *	writing out a relocatable object. At this point we don't have any
 *	support for writing out a nice loader friendly format, and that
 *	may want to be a separate tool that consumes a resolved relocatable
 *	binary and generates a separate relocation block in the start of
 *	BSS.
 */
static void write_binary(FILE * op, FILE *mp)
{
	static struct objhdr hdr;
	uint8_t i;

	hdr.o_arch = arch;
	hdr.o_cpuflags = arch_flags;
	hdr.o_flags = obj_flags;
	memset(&hdr, 0, sizeof(hdr));
	hdr.o_arch = arch;
	hdr.o_cpuflags = arch_flags;
	hdr.o_flags = obj_flags;
	for (i = 0; i < OSEG; i++)
		hdr.o_size[i] = size[i];

	rewind(op);

	if (verbose)
		printf("Writing binary\n");
	if (ldmode == LD_NEO) {
		static const uint8_t zero16[16] = { 0 };
		fwrite(zero16, 16, 1, op);
	} else if (!rawstream) {
		fwrite(&hdr, sizeof(hdr), 1, op);
	}
	if (!rawstream)
		renumber_symbols();
	if ((ldmode == LD_NEO || ldmode == LD_FUZIX || ldmode == LD_RFLAG) && size[0]) {
		fprintf(stderr, "Cannot build a Fuzix or relocatable binary including absolute segments.\n");
		exit(1);
	}
	if (!rawstream) {
		/* Emit all non-BSS segment streams with exact o_segbase[] offsets */
		for (i = 0; i < OSEG; i++) {
			if (i == BSS)
				continue;
			hdr.o_segbase[i] = ftell(op);
			write_stream(op, i);
		}
		hdr.o_symbase = ftell(op);
		if (!strip)
			write_symbols(op);
	} else {
		if (ldmode != LD_FUZIX && ldmode != LD_NEO)
			write_stream(op, ABSOLUTE);
		write_stream(op, CODE);
		if (ldmode == LD_FUZIX || ldmode == LD_NEO)
			write_stream(op, LITERAL);
		write_stream(op, DATA);
		if (ldmode == LD_ABSOLUTE) {
			for (i = 4; i < OSEG; i++)
				write_stream(op, i);
		} else {
			for (i = 5; i < OSEG; i++) {
				if (i != LITERAL && !(ldmode == LD_NEO && i >= BANK1 && i <= BANK15) && size[i]) {
					fprintf(stderr, "Unsupported data in non-standard segment %d.\n", i);
					break;
				}
			}
		}
	}
	hdr.o_dbgbase = ftell(op);
	hdr.o_magic = MAGIC_OBJ;
	if (err == 0) {
		if (ldmode == LD_NEO) {
			uint32_t data_end = base[DATA] + size[DATA];
			uint32_t pad;
			uint16_t k, a_text, a_bss, dstart;
			uint8_t neo_hdr[16];
			a_text = (uint16_t)((base[BSS] - 0x011000UL) & 0xFFFFU);
			a_bss = size[BSS];
			xfseek(op, 16L + (long)(data_end - base[CODE]));
			if (!neo_is_mb) {
				uint32_t tr_bytes = (uint32_t)neo_reloc_count * 2UL + 6UL;
				if (neo_reloc_count != neo_reloc_cap)
					error("NEO reloc count mismatch");
				pad = base[BSS] - tr_bytes - data_end;
				while (pad--)
					fputc(0, op);
				for (k = 0; k < neo_reloc_count; k++) {
					fputc(neo_relocs[k].off & 0xFFU, op);
					fputc(neo_relocs[k].off >> 8, op);
				}
				dstart = (uint16_t)(base[DATA] & 0xFFFFU);
				fputc(dstart & 0xFFU, op); fputc(dstart >> 8, op);
				fputc(neo_reloc_count & 0xFFU, op); fputc(neo_reloc_count >> 8, op);
				fputc(0x43, op); fputc(0x52, op);
			} else {
				uint8_t lb, mb_hdr[8], desc[8];
				uint8_t total_extra = neo_code_extra + neo_ram_extra;
				if (total_extra > 15)
					error("MB81 exceeds 15 extra banks");
				pad = base[BSS] - data_end;
				while (pad--)
					fputc(0, op);
				/* 8-byte MB81 header (0x424D) at file offset a_text */
				mb_hdr[0] = 0x4D; mb_hdr[1] = 0x42;
				mb_hdr[2] = neo_code_extra; mb_hdr[3] = neo_ram_extra;
				mb_hdr[4] = neo_reloc_cap & 0xFFU; mb_hdr[5] = neo_reloc_cap >> 8;
				mb_hdr[6] = 0; mb_hdr[7] = 0;
				fwrite(mb_hdr, 8, 1, op);
				/* code_extra x 8-byte descriptors: (load_off=0, payload_len, bss_start=0, bss_len=0) */
				for (lb = 1; lb <= neo_code_extra; lb++) {
					uint16_t plen = size[BANK1 + lb - 1];
					desc[0] = 0; desc[1] = 0;
					desc[2] = plen & 0xFFU; desc[3] = plen >> 8;
					desc[4] = 0; desc[5] = 0;
					desc[6] = 0; desc[7] = 0;
					fwrite(desc, 8, 1, op);
				}
				/* Concatenated extra bank payloads */
				for (lb = 1; lb <= neo_code_extra; lb++)
					write_stream(op, BANK1 + lb - 1);
				if (neo_reloc_count != neo_reloc_cap)
					error("MB81 reloc count mismatch");
				if (verbose)
					printf("MB81 relocations: %u (fork RAM cache capacity: 1344)\n", neo_reloc_count);
				if (neo_reloc_count > 1344)
					fprintf(stderr, "Warning: %u MB81 relocs exceed kernel fork cache (1344); exec works but fork() will miss %u relocs\n",
						neo_reloc_count, (unsigned)(neo_reloc_count - 1344U));
				/* 3-byte relocation records: ((src_lb<<4)|dst_lb, off16) */
				for (k = 0; k < neo_reloc_count; k++) {
					fputc(neo_relocs[k].banks, op);
					fputc(neo_relocs[k].off & 0xFFU, op);
					fputc(neo_relocs[k].off >> 8, op);
				}
			}
			neo_hdr[0] = 0xA8; neo_hdr[1] = 0x80;
			neo_hdr[2] = 0x03; neo_hdr[3] = 0x02;
			neo_hdr[4] = 0x10;
			neo_hdr[5] = neo_is_mb ? (uint8_t)(0x80U | (neo_code_extra + neo_ram_extra)) : 0x00;
			neo_hdr[6] = a_text & 0xFFU; neo_hdr[7] = a_text >> 8;
			neo_hdr[8] = 0x00; neo_hdr[9] = 0x00;
			neo_hdr[10] = a_bss & 0xFFU; neo_hdr[11] = a_bss >> 8;
			neo_hdr[12] = 0x10; neo_hdr[13] = 0xE0;
			neo_hdr[14] = 0x00; neo_hdr[15] = 0x00;
			xfseek(op, 0);
			fwrite(neo_hdr, 16, 1, op);
			fchmod(fileno(op), 0755);
		} else if (!rawstream) {
			xfseek(op, 0);
			fwrite(&hdr, sizeof(hdr), 1, op);
		} else
			fchmod(fileno(op), 0755);
	}
}

/*
 *	Scan through all the object modules in this ar archive and offer
 *	them to the linker.
 */
static void process_library(const char *name)
{
    static struct ar_hdr ah;
    static char extname[64];
    off_t pos = SARMAG;
    unsigned long size;

    while (1) {
        unsigned long extlen = 0;
        off_t mpos;
        int skip = 0;
        io_lseek(pos);
        if (io_read(&ah, sizeof(ah)) != sizeof(ah))
            break;
        if (ah.ar_fmag[0] != 96 || ah.ar_fmag[1] != '\n') {
            printf("Bad fmag %02X %02X\n",
                ah.ar_fmag[0], ah.ar_fmag[1]);
            break;
        }
        size = (unsigned long)atol(ah.ar_size);
        pos += sizeof(ah);
        mpos = pos;
        if (memcmp(ah.ar_name, "#1/", 3) == 0) {
            size_t rlen;
            extlen = (unsigned long)atol(ah.ar_name + 3);
            rlen = (extlen < sizeof(extname) - 1) ? (size_t)extlen : (sizeof(extname) - 1);
            io_lseek(pos);
            if (rlen > 0)
                io_read(extname, rlen);
            extname[rlen] = '\0';
            libentry = extname;
            mpos = pos + (off_t)extlen;
            if (strncmp(extname, "__.SYMDEF", 9) == 0)
                skip = 1;
        } else {
            libentry = ah.ar_name;
            if (strncmp(ah.ar_name, "__.SYMDEF", 9) == 0 ||
                (ah.ar_name[0] == '/' && (ah.ar_name[1] == ' ' || ah.ar_name[1] == '/')) ||
                strncmp(ah.ar_name, ".RANLIB", 7) == 0)
                skip = 1;
        }
        if (!skip && extlen <= size && !have_object(mpos, name))
            load_object(mpos, 1, name);
        pos += size;
        if (pos & 1)
            pos++;
    }
    libentry = NULL;
}

#define MAX_LIB_DIRS 16
static const char *lib_dirs[MAX_LIB_DIRS];
static int num_lib_dirs;
#define MAX_EARLY_LIBS 32
static const char *early_libs[MAX_EARLY_LIBS];
static int num_early_libs;

static void add_lib_dir(const char *dir)
{
    if (num_lib_dirs < MAX_LIB_DIRS)
        lib_dirs[num_lib_dirs++] = dir;
}

static int try_lib_dir(const char *dir, size_t dlen, const char *lname, char *out, size_t osz)
{
    size_t llen = strlen(lname);
    if (dlen == 0 || dlen + llen + 7 >= osz)
        return 0;
    memcpy(out, dir, dlen);
    out[dlen] = '/';
    memcpy(out + dlen + 1, "lib", 3);
    memcpy(out + dlen + 4, lname, llen);
    memcpy(out + dlen + 4 + llen, ".a", 3);
    return access(out, R_OK) == 0;
}

static char *ld_strdup(const char *s)
{
    size_t n = strlen(s) + 1;
    char *p = xmalloc(n);
    memcpy(p, s, n);
    return p;
}

static char *resolve_library(const char *lname)
{
    char buf[256];
    int i;
    const char *env;
    static const char *const defaults[] = { "/usr/lib", "/lib", NULL };

    for (i = 0; i < num_lib_dirs; i++) {
        if (try_lib_dir(lib_dirs[i], strlen(lib_dirs[i]), lname, buf, sizeof(buf)))
            return ld_strdup(buf);
    }
    env = getenv("LDLIB");
    if (env != NULL) {
        const char *seg = env;
        for (;;) {
            const char *col = strchr(seg, ':');
            size_t len = (col != NULL) ? (size_t)(col - seg) : strlen(seg);
            if (try_lib_dir(seg, len, lname, buf, sizeof(buf)))
                return ld_strdup(buf);
            if (col == NULL)
                break;
            seg = col + 1;
        }
    }
    for (i = 0; defaults[i] != NULL; i++) {
        if (try_lib_dir(defaults[i], strlen(defaults[i]), lname, buf, sizeof(buf)))
            return ld_strdup(buf);
    }
    fprintf(stderr, "%s: cannot find -l%s\n", arg0, lname);
    exit(1);
    return NULL;
}

/*
 *	This is called for each object module and library passed on the
 *	command line and in the order given. We process them in that order
 *	including libraries, so you need to put termcap.a before libc.a etc
 *	or you'll get errors.
 */
static void add_object(const char *name, off_t off, int lib)
{
	static uint8_t x[SARMAG];
	io_open(name);
	if (off == 0 && !lib) {
		/* Is it a bird, is it a plane ? */
		io_read(x, SARMAG);
		if (memcmp(x, ARMAG, SARMAG) == 0) {
			/* No it's a library. Do the library until a
			   pass of the library resolves nothing. This isn't
			   as fast as we'd like but we need ranlib support
			   to do faster */
			do {
				if (verbose)
					printf(":: Library scan %s\n", name);
				progress = 0;
				io_lseek(SARMAG);
				process_library(name);
				if (verbose)
					printf(":: Pass resovled %d symbols\n", progress);
			/* FIXME: if we counted unresolved symbols we might
			   be able to exit earlier ? */
			/* Don't rescan libs */
			} while (progress);
			io_close();
			return;
		}
	}
	io_lseek(off);
	load_object(off, lib, name);
	io_close();
}

/*
 *	Process the arguments, open the files and run the entire show
 */
int main(int argc, char *argv[])
{
	int opt;
	int i;
	FILE *bp, *mp = NULL;

	arg0 = argv[0];

	while ((opt = getopt(argc, argv, "rbNFvtsiu:o:m:f:l:P:A:B:C:D:L:R:S:X:Z:")) != -1) {
		switch (opt) {
		case 'r':
			ldmode = LD_RFLAG;
			break;
		case 'b':
			ldmode = LD_ABSOLUTE;
			strip = 1;
			break;
		case 'N':
			ldmode = LD_NEO;
			strip = 1;
			break;
		case 'F':
			ldmode = LD_FUZIX;
			break;
		case 'v':
			printf("FuzixLD 0.2.1\n");
			break;
		case 't':
			verbose = 1;
			break;
		case 'o':
			outname = optarg;
			break;
		case 'm':
			mapname = optarg;
			break;
		case 'u':
			insert_internal_symbol(optarg, -1, 0);
			break;
		case 's':
			strip = 1;
			break;
		case 'i':
			split_id = 1;
			break;
		case 'f':
			segmentorder = optarg;
			break;
		case 'A':
			align = xstrtoul(optarg);
			if (align == 0)
				align = 1;
			break;
		case 'B':	/* BSS */
			base[3] = xstrtoul(optarg);
			baseset[3] = 1;
			break;
		case 'C':	/* CODE */
			base[1] = xstrtoul(optarg);
			baseset[1] = 1;
			break;
		case 'D':	/* DATA */
			base[2] = xstrtoul(optarg);
			baseset[2] = 1;
			break;
		case 'L':	/* LITERAL */
			base[7] = xstrtoul(optarg);
			baseset[7] = 1;
			break;
		case 'l':	/* Library name before first positional object */
			if (num_early_libs < MAX_EARLY_LIBS)
				early_libs[num_early_libs++] = optarg;
			break;
		case 'P':	/* Library search directory (for -l<name>) */
			add_lib_dir(optarg);
			break;
		case 'R':	/* Extra pure-RAM heap banks (MB81) */
			neo_ram_extra = (uint8_t)xstrtoul(optarg);
			break;
		case 'S':	/* Shared/Common */
			base[6] = xstrtoul(optarg);
			baseset[6] = 1;
			break;
		case 'X':	/* DISCARD */
			base[5] = xstrtoul(optarg);
			baseset[5] = 1;
			break;
		case 'Z':	/* ZP / DP */
			base[4] = xstrtoul(optarg);
			baseset[4] = 1;
			break;
		default:
			fprintf(stderr, "%s: name ...\n", argv[0]);
			exit(1);
		}
	}
	if (outname == NULL)
		outname = "a.out";

	if (ldmode != LD_ABSOLUTE && ldmode != LD_NEO) {
		for (i = 0; i < OSEG; i++) {
			if (baseset[i]) {
				fprintf(stderr, "%s: cannot set addresses except in absolute/NEO mode.\n", argv[0]);
				exit(1);
			}
		}
	}
	if (ldmode == LD_ABSOLUTE && split_id) {
		fprintf(stderr, "%s: split I/D absolute is not yet supported.\n", argv[0]);
		exit(1);
	}
	if (ldmode == LD_NEO) {
		if (!baseset[CODE]) {
			baseset[CODE] = 1;
			base[CODE] = 0x011010UL;	/* Bank 1, right after 16-byte 0x80A8 header */
		}
		if (!baseset[ZP])
			base[ZP] = 0x000000UL;	/* Bank 0 DP default ($0000, override with -Z) */
	} else if (ldmode == LD_FUZIX) {
		baseset[CODE] = 1;
		base[CODE] = 0x0100;
		base[ZP] = 0x28;	/* Skip I/O space */
	}
	if (ldmode == LD_NEO || ldmode == LD_FUZIX || ldmode == LD_ABSOLUTE)
		rawstream = 1;
	for (i = 0; i < num_early_libs; i++) {
		char *lpath = resolve_library(early_libs[i]);
		if (verbose)
			printf("Loading %s\n", lpath);
		add_object(lpath, 0, 0);
	}
	while (optind < argc) {
		const char *arg = argv[optind];
		if (arg[0] == '-' && arg[1] == 'P') {
			const char *dir = arg[2] ? (arg + 2) : ((optind + 1 < argc) ? argv[++optind] : NULL);
			if (dir == NULL) {
				fprintf(stderr, "%s: -P requires a directory\n", argv[0]);
				exit(1);
			}
			add_lib_dir(dir);
		} else if (arg[0] == '-' && arg[1] == 'l') {
			const char *lname = arg[2] ? (arg + 2) : ((optind + 1 < argc) ? argv[++optind] : NULL);
			char *lpath;
			if (lname == NULL || !*lname) {
				fprintf(stderr, "%s: -l requires a library name\n", argv[0]);
				exit(1);
			}
			lpath = resolve_library(lname);
			if (verbose)
				printf("Loading %s\n", lpath);
			add_object(lpath, 0, 0);
		} else {
			if (verbose)
				printf("Loading %s\n", arg);
			add_object(arg, 0, 0);
		}
		optind++;
	}
	if (ldmode == LD_NEO)
		count_neo_relocs();
	if (verbose)
		printf("Computing memory map.\n");
	set_segment_bases();
	if (verbose)
		printf("Writing output.\n");

	bp = xfopen(outname, "w");
	if (mapname) {
		mp = xfopen(mapname, "w");
		if (verbose)
			printf("Writing map file.\n");
		write_map_file(mp);
		fclose(mp);
	}
	write_binary(bp,mp);
	xfclose(bp);
	exit(err);
}
