/*
 * 6502 assembler.
 * Assemble one line of input.
 * Knows all the dirt.
 */
#include	"as.h"

static unsigned idx_size;
static unsigned acc_size;
static unsigned smart_mode;
static unsigned cputype = CPU_65C816;
static uint8_t reltab[1024];
static unsigned int nextrel;

int passbegin(int pass)
{
	cputype = CPU_65C816;
	cpu_flags |= OA_6502_65C02 | OA_6502_65C816;
	segment = 1;
	idx_size = 1;
	acc_size = 1;
	smart_mode = 1;
	if (pass == 3)
		nextrel = 0;
	return 1;
}

static void setnextrel(int flag)
{
	if (nextrel == 8 * sizeof(reltab))
		aerr(TOO_MANY_BRA);
	if (flag)
		reltab[nextrel >> 3] |= (1 << (nextrel & 7));
	nextrel++;
}

static unsigned int getnextrel(void)
{
	unsigned int n = reltab[nextrel >> 3] & (1 << (nextrel & 7));
	nextrel++;
	return n;
}

static void require_cpu(unsigned x)
{
	if (cputype < x)
		aerr(BADCPU);
}

static int requirexy(ADDR *ap)
{
	int r = (ap->a_type & TMREG);
	if ((ap->a_type & TMMODE) != TBR || (r != X  && r != Y))
		aerr(INVALID_REG);
	return r;
}

static int requirexys(ADDR *ap)
{
	int r = (ap->a_type & TMREG);
	if ((ap->a_type & TMMODE) != TBR || (r != X && r != Y && r != S))
		aerr(INVALID_REG);
	return r;
}

/*
 * Deal with the syntactic mess 6502 assembler has
 *
 * In some cases (JSR JMP and definitions - eg .word)
 * $ABCD means a constant everywhere else that is #ABCD
 */

static void constify(ADDR *ap)
{
	if ((ap->a_type & TMMODE) == (TUSER|TMINDIR))
		ap->a_type = TUSER;
}

static void make_zp(ADDR *ap)
{
	/* TODO: deal with non zero DP via some kind of option. Also
	   we should check syms we know are not ZP and error them. Right now
	   this will catch it anyway but for the wrong reasons */
	if (ap->a_value > 255) {
		qerr(RANGE);
		return;
	}
	ap->a_segment = ZP;
	return;
}

/* Get an expression that is implicitly zero page */
static void expr1_zp(ADDR *ap)
{
	unsigned c = getnb();
	if (c != '@')
		unget(c);
	expr1(ap, LOPRI, 0);
	make_zp(ap);
}
	
/* Get an expression that might be zero page */
static void expr1_maybe_zp(ADDR *ap)
{
	unsigned c = getnb();
	if (c != '@')
		unget(c);
	expr1(ap, LOPRI, 0);
	if (c == '@')
		make_zp(ap);
}
	
/*
 * Read in an address
 * descriptor, and fill in
 * the supplied "ADDR" structure
 * with the mode and value.
 * Exits directly to "qerr" if
 * there is no address field or
 * if the syntax is bad.
 */
/* Read a scalar/address expression without consuming trailing ",expr" as indexing. */
static void getexpr(ADDR *ap, int allow_hash)
{
	int c;

	ap->a_type = 0;
	ap->a_flags = 0;
	ap->a_sym = NULL;

	c = getnb();
	if (allow_hash && c == '#')
		c = getnb();
	if (c == '<')
		ap->a_flags |= A_LOW;
	else if (c == '>')
		ap->a_flags |= A_HIGH;
	else if (c == '^') {
		require_cpu(CPU_65C816);
		ap->a_flags |= A_BANK;
	} else
		unget(c);
	expr1_maybe_zp(ap);
	istuser(ap);
}

void getaddr(ADDR *ap)
{
	int reg;
	int c;
	int force_long = 0;
	int force_abs = 0;
	ADDR tmp;

	ap->a_type = 0;
	ap->a_flags = 0;
	ap->a_sym = NULL;

	c = getnb();

	/* #foo, #<foo, #>foo, #^foo */
	if (c == '#') {
		c = getnb();
		if (c == '<')
			ap->a_flags |= A_LOW;
		else if (c == '>')
			ap->a_flags |= A_HIGH;
		else if (c == '^') {
			require_cpu(CPU_65C816);
			ap->a_flags |= A_BANK;
		} else
			unget(c);
		expr1_maybe_zp(ap);
		istuser(ap);
		return;
	}
	/* 65C816 [dp] and [dp],y */
	if (c == '[') {
		require_cpu(CPU_65C816);
		expr1_zp(ap);
		if (getnb() != ']')
			aerr(SQUARE_EXPECTED);
		c = getnb();
		if (c == ',') {
			expr1(&tmp, LOPRI, 0);
			if (requirexy(&tmp) != Y)
				aerr(INVALID_REG);
			ap->a_type = TZPYL_IND;
			return;
		}
		unget(c);
		ap->a_type = TZP_INDL;
		return;
	}
	/* (dp), (dp),y, (dp,x), and 65C816 (sr,s),y */
	if (c == '(') {
		expr1_maybe_zp(ap);
		c = getnb();
		/* (xxx) -- check for ,y */
		if (c == ')') {
			make_zp(ap);
			c = getnb();
			if (c == ',') {
				expr1(&tmp, LOPRI, 0);
				if (requirexy(&tmp) != Y)
					aerr(INVALID_REG);
				ap->a_type |= TZPY_IND;
				return;
			}
			unget(c);
			ap->a_type = TZP_IND;
			return;
		}
		/* (xxx,x) or 65C816 (sr,s),y */
		if (c == ',') {
			expr1(&tmp, LOPRI, 0);
			if (getnb() != ')')
				aerr(BRACKET_EXPECTED);
			reg = requirexys(&tmp);
			if (reg == S) {
				require_cpu(CPU_65C816);
				if (ap->a_segment == ABSOLUTE && ap->a_value > 255)
					qerr(RANGE);
				if (getnb() != ',')
					aerr(MISSING_COMMA);
				expr1(&tmp, LOPRI, 0);
				if (requirexy(&tmp) != Y)
					aerr(INVALID_REG);
				ap->a_type = TSRY_IND;
				return;
			}
			if (reg != X)
				aerr(INVALID_REG);
			make_zp(ap);
			ap->a_type |= TZPX_IND;
			return;
		}
		aerr(BRACKET_EXPECTED);
	}
	/* Optional explicit 16-bit absolute (| / !) or 24-bit long (f:) prefix */
	if (c == '|' || c == '!') {
		force_abs = 1;
	} else if ((c == 'f' || c == 'F') && *ip == ':') {
		require_cpu(CPU_65C816);
		get(); /* consume ':' */
		force_long = 1;
	} else {
		unget(c);
	}

	expr1_maybe_zp(ap);

	c = getnb();

	/* foo,[x|y|s] */
	if (c == ',') {
		expr1(&tmp, LOPRI, 0);
		reg = requirexys(&tmp);
		if (reg == S) {
			require_cpu(CPU_65C816);
			if (force_long || force_abs)
				aerr(BADMODE);
			if (ap->a_segment == ABSOLUTE && ap->a_value > 255)
				qerr(RANGE);
			ap->a_type = TSR;
			return;
		}
		if (reg == X) {
			if (force_long || (!force_abs && cputype >= CPU_65C816 && ap->a_segment == ABSOLUTE && ap->a_sym == NULL && ap->a_value > 0xFFFFUL)) {
				if (ap->a_segment == ABSOLUTE && ap->a_sym == NULL && ap->a_value > 0xFFFFFFUL)
					qerr(RANGE);
				ap->a_type = TALX_IND;
			} else if (!force_abs && ap->a_segment == ZP)
				ap->a_type |= TZPX;
			else
				ap->a_type |= TABSX;
		} else {
			if (force_long)
				aerr(BADMODE);
			if (!force_abs && ap->a_segment == ZP)
				ap->a_type |= TZPY;
			else
				ap->a_type |= TABSY;
		}
		return;
	}
	unget(c);
	if (!force_abs && !force_long && (ap->a_type & TMMODE) == TBR && (ap->a_type & TMREG) == A)
		ap->a_type = TACCUM;
	else if (force_long || (!force_abs && cputype >= CPU_65C816 && ap->a_segment == ABSOLUTE && ap->a_sym == NULL && ap->a_value > 0xFFFFUL)) {
		if (ap->a_segment == ABSOLUTE && ap->a_sym == NULL && ap->a_value > 0xFFFFFFUL)
			qerr(RANGE);
		ap->a_type = TABSL;
	} else { /* absolute or zp */
		if (!force_abs && ap->a_segment == ZP)
			ap->a_type = TZP;
		else
			ap->a_type = TUSER|TMINDIR;
	}
}

/* Handle the corner case of labels in direct page being used as relative
   branches from the overlapping 'absolute' space. Assumes DP = 0 */
static int segment_incompatible(ADDR *ap)
{
	if (ap->a_segment == segment)
		return 0;
	if (ap->a_segment == 4 && segment == 0 && ap->a_value < 256)
		return 0;
	return 1;
}

uint8_t class2_mask(uint8_t opcode, uint16_t type, uint8_t mode)
{
	uint8_t r = 0;

	switch(type & TMADDR) {
		case 0:
			if (type & TMINDIR)
				r = 3;
			else
				r = 0;
			break;
		case TZP:
			r = 1;
			break;
		case TACCUM:
			if (opcode & 0x80)
				qerr(BADMODE);
			r = 2;
			break;
		case TZPX:
			if (mode == 1)
				qerr(BADMODE);
			r = 5;
			break;
		case TZPY:
			if (mode == 0)
				qerr(BADMODE);
			r = 5;
			break;
		case TABSX:
			if (mode == 0)
				r = 7;
			else
				qerr(BADMODE);
			break;
		case TABSY:
			if (mode == 1)
				r = 7;
			else
				qerr(BADMODE);
			break;
		default:
			aerr(BADMODE);
			break;
	}
	return r;
}
/*
 * Assemble one line.
 * The line in in "ib", the "ip"
 * scans along it. The code is written
 * right out.
 */
void asmline(void)
{
	SYM *sp;
	int c;
	int opcode;
	int32_t disp;
	int reg;
	VALUE value;
	int delim;
	SYM *sp1;
	char id[NCPS];
	char id1[NCPS];
	ADDR a1;
	ADDR a2;
	unsigned size;

loop:
	if ((c=getnb())=='\n' || c==';')
		return;
	if (isdigit(c) && *ip == ':') {
		int d = c - '0';
		get(); /* consume ':' */
		make_num_label(id, d, ++num_def_count[d]);
		goto deflabel;
	}
	if (isalpha(c) == 0 && c != '_' && c != '.')
		qerr(UNEXPECTED_CHR);
	getid(id, c);
	if ((c=getnb()) == ':') {
		if (id[0] == '.')
			mangle_local_id(id);
		else if (!cur_line_is_macro)
			local_scope_id++;
deflabel:
		sp = lookup(id, uhash, 1);
		if (pass == 0) {
			if ((sp->s_type&TMMODE) != TNEW
			&&  (sp->s_type&TMASG) == 0)
				sp->s_type |= TMMDF;
			sp->s_type &= ~TMMODE;
			sp->s_type |= TUSER;
			sp->s_value = dot[segment];
			sp->s_segment = segment;
		} else if (pass != 3) {
			/* Don't check for duplicates, we did it already
			   and we will confuse ourselves with the pass
			   before. Instead blindly update the values */
			sp->s_type &= ~TMMODE;
			sp->s_type |= TUSER;
			sp->s_value = dot[segment];
			sp->s_segment = segment;
		} else {
			if ((sp->s_type&TMMDF) != 0)
				as_err('m', MULTIPLE_DEFS);
			if (sp->s_value != dot[segment])
				as_err('p', PHASE_ERROR);
		}
		sp->s_defpass = (uint8_t)(pass + 1);
		goto loop;
	}
	/*
	 * If the first token is an
	 * id and not an operation code,
	 * assume that it is the name in front
	 * of an "equ" assembler directive.
	 */
	if (macro_is_defined_pass(id)) {
		unget(c);
		macro_invoke(id);
		return;
	}
	if ((sp=lookup(id, phash, 0)) == NULL) {
		getid(id1, c);
		if ((sp1=lookup(id1, phash, 0)) == NULL
		||  (sp1->s_type&TMMODE) != TEQU) {
			as_err('o', SYNTAX_ERROR);
			return;
		}
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		sp = lookup(id, uhash, 1);
		if ((sp->s_type&TMMODE) != TNEW
		&&  (sp->s_type&TMASG) == 0)
			as_err('m', MULTIPLE_DEFS);
		sp->s_type &= ~TMMODE;
		sp->s_type |= TUSER|TMASG;
		sp->s_value = a1.a_value;
		sp->s_segment = a1.a_segment;
		sp->s_defpass = (uint8_t)(pass + 1);
		/* FIXME: review .equ to an external symbol/offset and
		   what should happen */
		goto loop;
	}
	unget(c);
	opcode = sp->s_value;
	switch (sp->s_type&TMMODE) {
	case TORG:
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		if (a1.a_segment != ABSOLUTE)
			qerr(MUST_BE_ABSOLUTE);
		outsegment(ABSOLUTE);
		dot[segment] = a1.a_value;
		/* Tell the binary generator we've got a new absolute
		   segment. */
		outabsolute(a1.a_value);
		break;

	case TEXPORT:
		getid(id, getnb());
		sp = lookup(id, uhash, 1);
		sp->s_type |= TPUBLIC;
		break;
		/* .code etc */

	case TSEGMENT:
		segment = sp->s_value;
		/* Tell the binary generator about a segment switch to a non
		   absolute segnent */
		outsegment(segment);
		break;

	case TDEFB:
		do {
			getexpr(&a1, 0);
			outrab(&a1);
		} while ((c=getnb()) == ',');
		unget(c);
		break;

	case TDEFW:
		do {
			getexpr(&a1, 0);
			outraw(&a1);
		} while ((c=getnb()) == ',');
		unget(c);
		break;

	case TDEFL:
		do {
			getexpr(&a1, 0);
			outral(&a1);
		} while ((c=getnb()) == ',');
		unget(c);
		break;

	case TDEFM:
		if ((delim=getnb()) == '\n')
			qerr(MISSING_DELIMITER);
		while ((c=get()) != delim) {
			if (c == '\n')
				qerr(MISSING_DELIMITER);
			if (c == '\\') {
				c = get();
				if (c == '\n')
					qerr(MISSING_DELIMITER);
				switch (c) {
				case 'n': c = '\n'; break;
				case 'r': c = '\r'; break;
				case 't': c = '\t'; break;
				case '0': c = '\0'; break;
				default: break;
				}
			}
			outab(c);
		}
		break;

	case TDEFZ:
		if ((delim=getnb()) == '\n')
			qerr(MISSING_DELIMITER);
		while ((c=get()) != delim) {
			if (c == '\n')
				qerr(MISSING_DELIMITER);
			if (c == '\\') {
				c = get();
				if (c == '\n')
					qerr(MISSING_DELIMITER);
				switch (c) {
				case 'n': c = '\n'; break;
				case 'r': c = '\r'; break;
				case 't': c = '\t'; break;
				case '0': c = '\0'; break;
				default: break;
				}
			}
			outab(c);
		}
		outab(0);
		break;

	case TDEFS:
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		/* Write out the bytes. The BSS will deal with the rest */
		for (value = 0 ; value < a1.a_value; value++)
			outab(0);
		break;

	case TCPU:
		cputype = opcode;
		if (opcode == CPU_65C02)
			cpu_flags |= OA_6502_65C02;
		else if (opcode == CPU_65C816)
			cpu_flags |= OA_6502_65C02 | OA_6502_65C816;
		break;
	case TI:
		idx_size = opcode;
		break;
	case TA:
		acc_size = opcode;
		break;
	case TSMART:
		smart_mode = opcode;
		break;
	case TALIGN:
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		if (a1.a_segment != ABSOLUTE || a1.a_value == 0)
			qerr(RANGE);
		value = dot[segment] % a1.a_value;
		if (value != 0) {
			value = a1.a_value - value;
			while (value--)
				outab(0);
		}
		break;
	case TINCLUDE: {
		char incpath[128];
		int idx = 0;
		delim = getnb();
		if (delim != '"' && delim != '\'')
			qerr(MISSING_DELIMITER);
		while ((c = get()) != delim) {
			if (c == '\n')
				qerr(MISSING_DELIMITER);
			if (idx < (int)sizeof(incpath) - 1)
				incpath[idx++] = (char)c;
		}
		incpath[idx] = '\0';
		include_push(incpath);
		return;
	}
	case TBANK:
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		if (a1.a_segment != ABSOLUTE || a1.a_value > 15)
			qerr(RANGE);
		segment = (a1.a_value == 0) ? CODE : (BANK1 + (int)a1.a_value - 1);
		outsegment(segment);
		break;
	case TMACRO:
		macro_define();
		return;
	case TENDM:
		printf("%s: %d: A: Unexpected .endm outside .macro.\n", fname, line);
		noobj = 1;
		return;
	case TIF:
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		if (a1.a_segment != ABSOLUTE)
			qerr(MUST_BE_ABSOLUTE);
		cond_push(a1.a_value != 0);
		break;
	case TIFDEF:
	case TIFNDEF:
		getid(id, getnb());
		sp1 = lookup(id, uhash, 0);
		value = ((sp1 != NULL && sp1->s_defpass == (uint8_t)(pass + 1)) || macro_is_defined_pass(id)) ? 1 : 0;
		cond_push((sp->s_type & TMMODE) == TIFDEF ? (int)value : !value);
		break;
	case TELSE:
		cond_else();
		break;
	case TENDIF:
		cond_endif();
		break;
	case TINCBIN: {
		char binpath[128];
		int idx = 0;
		uint32_t boff = 0, bcnt = 0;
		int has_cnt = 0;
		FILE *bfp;
		int bc;
		delim = getnb();
		if (delim != '"' && delim != '\'')
			qerr(MISSING_DELIMITER);
		while ((c = get()) != delim) {
			if (c == '\n')
				qerr(MISSING_DELIMITER);
			if (idx < (int)sizeof(binpath) - 1)
				binpath[idx++] = (char)c;
		}
		binpath[idx] = '\0';
		c = getnb();
		if (c == ',') {
			getexpr(&a1, 0);
			constify(&a1);
			istuser(&a1);
			if (a1.a_segment != ABSOLUTE)
				qerr(MUST_BE_ABSOLUTE);
			boff = a1.a_value;
			c = getnb();
			if (c == ',') {
				getexpr(&a1, 0);
				constify(&a1);
				istuser(&a1);
				if (a1.a_segment != ABSOLUTE)
					qerr(MUST_BE_ABSOLUTE);
				bcnt = a1.a_value;
				has_cnt = 1;
			} else {
				unget(c);
			}
		} else {
			unget(c);
		}
		bfp = open_search_file(binpath, "rb");
		if (bfp == NULL) {
			fprintf(stderr, "%s: %d: cannot open incbin '%s'\n", fname, line, binpath);
			noobj = 1;
			return;
		}
		if (boff > 0 && fseek(bfp, (long)boff, SEEK_SET) != 0) {
			fprintf(stderr, "%s: %d: incbin seek failed '%s'\n", fname, line, binpath);
			fclose(bfp);
			noobj = 1;
			return;
		}
		while ((!has_cnt || bcnt > 0) && (bc = fgetc(bfp)) != EOF) {
			outab(bc & 0xFF);
			if (has_cnt)
				bcnt--;
		}
		fclose(bfp);
		break;
	}
	case TREPT:
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		if (a1.a_segment != ABSOLUTE)
			qerr(MUST_BE_ABSOLUTE);
		rept_define(a1.a_value);
		return;
	case TENDR:
		printf("%s: %d: A: Unexpected .endr outside .rept.\n", fname, line);
		noobj = 1;
		return;

	case TREL8:	/* Branch */
		/* Algorithm:
			Pass 0: generate worst case code. We then know things
				that can safely be turned short because more
				shortening will only reduce gap
			Pass 1: generate code case based upon pass 0 but now
				using short branch conditionals
			Pass 2: repeat this because pass 1 causes a lot of
				collapses. Pin down the choices we made.
			Pass 3: generate code. We don't "fix" any further
				possible shortenings because we need the
				addresses in pass 3 to exactly match pass 2
		*/
		getaddr(&a1);
		disp = (int32_t)a1.a_value - (int32_t)dot[segment] - 2L;
		if (pass == 3)
			c = getnextrel();
		else {
			c = 0;
			if (pass == 0 || segment_incompatible(&a1) || disp<-128 || disp>127 )
				c = 1;
			if (pass == 2)
				setnextrel(c);
		}
		if (c) {
			outab(opcode ^ 0x20);	/* reverse branch */
			outab(3);	/* Over the jump */
			outab(0x4C);	/* JMP */
			outraw(&a1);
		} else {
			outab(opcode);
			/* Should never happen */
			if (disp < -128 || disp > 127)
				aerr(BRA_RANGE);
			outab(disp);
		}
		break;
	case TREL8C:
		/* Similar but without condition so we can just swap for
		   a jump or brl */
		require_cpu(CPU_65C02);
		getaddr(&a1);
		disp = (int32_t)a1.a_value - (int32_t)dot[segment] - 2L;
		if (pass == 3)
			c = getnextrel();
		else {
			c = 0;
			if (pass == 0 || segment_incompatible(&a1) || disp<-128 || disp>127 )
				c = 1;
			if (pass == 2)
				setnextrel(c);
		}
		if (c) {
			outab(0x4C);	/* JMP */
			outraw(&a1);
		} else {
			outab(opcode);
			/* Should never happen */
			if (disp < -128 || disp > 127)
				aerr(BRA_RANGE);
			outab(disp);
		}
		break;
	case TREL16:
		require_cpu(CPU_65C816);
		getaddr(&a1);
		if (a1.a_segment != segment)
			aerr(BRA_RANGE);
		disp = (int32_t)a1.a_value - (int32_t)dot[segment] - 3L;
		outab(opcode);
		outab(disp);
		outab(disp >> 8);
		break;
	case TJMP:
		/* jmp handles abs, (abs), (abs,x), 65C816 [abs] and long */
		c = getnb();
		if (c == '[') {
			require_cpu(CPU_65C816);
			getaddr(&a1);
			if (getnb() != ']')
				qerr(SQUARE_EXPECTED);
			if (a1.a_type != TZP && a1.a_type != (TUSER|TMINDIR))
				aerr(BADMODE);
			outab(0xDC);
			outraw(&a1);
			break;
		}
		if (c == '(') {
			getaddr(&a1);
			if (getnb() != ')')
				qerr(BRACKET_EXPECTED);
			if ((a1.a_type & TMADDR) == TABSX) {
				require_cpu(CPU_65C02);
				outab(0x7C);
				outraw(&a1);
				break;
			}
			if (a1.a_type != TZP && a1.a_type != (TUSER|TMINDIR))
				aerr(BADMODE);
			outab(0x6C);
			outraw(&a1);
			break;
		}
		unget(c);
		getaddr(&a1);
		if ((a1.a_type & TMADDR) == TABSL) {
			require_cpu(CPU_65C816);
			outab(0x5C);
			outral(&a1);
			break;
		}
		if (a1.a_type != (TUSER|TMINDIR) && a1.a_type != TZP)
			aerr(BADMODE);
		outab(opcode);
		outraw(&a1);
		break;
	case TJSR:
		/* JSR has absolute indexed indirect as a special case */
		c = getnb();
		if (c == '(') {
			getaddr(&a1);
			if (getnb() != ')')
				qerr(BRACKET_EXPECTED);
			if ((a1.a_type & TMADDR) != TABSX)
				aerr(BADMODE);
			require_cpu(CPU_65C816);
			outab(0xFC);
			outraw(&a1);
			break;
		}
		unget(c);
		getaddr(&a1);
		if (a1.a_type != (TUSER|TMINDIR) && a1.a_type != TZP)
			aerr(BADMODE);
		outab(opcode);
		outraw(&a1);
		break;

	case TBRK:
		if (opcode != 0x00)
			require_cpu(CPU_65C816);
		c = getnb();
		if (c == '\n' || c == ';') {
			unget(c);
			outab(opcode);
			outab(0);
			break;
		}
		unget(c);
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		outab(opcode);
		outrab(&a1);
		break;

	case TIMPL16:
		require_cpu(CPU_65C816);
		outab(opcode);
		break;
	case TIMPLC:
		require_cpu(CPU_65C02);
		/* Fall through */
	case TIMPL:
		outab(opcode);
		break;

	case TCLASS0:
		/* 0x80 ldy 0xA0 sty 0xC0 cpy 0xE0 cpx */
		getaddr(&a1);
		reg = class2_mask(opcode, a1.a_type, 0);
		/*  No accumulator */
		if (reg == 2 || reg == 4 || reg == 6)
			aerr(BADMODE);
		/* No store immediate; no sty abs,x; no cpy/cpx indexed */
		if (reg == 0 && opcode == 0x80)
			aerr(BADMODE);
		if (reg == 7 && opcode != 0xA0)
			aerr(BADMODE);
		if (reg == 5 && (opcode == 0xC0 || opcode == 0xE0))
			aerr(BADMODE);
		outab(opcode | (reg << 2));
		if (reg == 3 || reg == 7 || (reg == 0 && idx_size == 2))
			outraw(&a1);
		else
			outrab(&a1);
		break;

	case TCLASS0X:	/* BIT is weird */
		getaddr(&a1);
		switch(a1.a_type & TMADDR) {
			case 0:
				if (a1.a_type & TMINDIR) {
					outab(0x2C);
					outraw(&a1);
				} else {
					/* Immediate */
					require_cpu(CPU_65C02);
					outab(0x89);
					if (acc_size == 2)
						outraw(&a1);
					else
						outrab(&a1);
				}
				break;
			case TZP:
				outab(0x24);
				outrab(&a1);
				break;
			case TABSX:
				require_cpu(CPU_65C02);
				outab(0x3C);
				outraw(&a1);
				break;
			case TZPX:
				require_cpu(CPU_65C02);
				outab(0x34);
				outrab(&a1);
				break;
			default:
				qerr(BADMODE);
		}
		break;

	case TCLASS1:
		getaddr(&a1);
		size = 1;
		switch(a1.a_type & TMADDR) {
			case TZPX_IND:
				/* (zp,x) */
				reg = 0;
				break;
			case TZP: /* zp */
				reg = 0x04;
				break;
			case 0:	/* #imm or abs */
				if (a1.a_type & TMINDIR) {
					/* Absolute */
					reg = 0x0C;
					size = 2;
				} else {
					/* Immediate */
					reg = 0x08;
					size = acc_size;
				}
				break;
			case TZPY_IND:	/* (zp),y */
				reg = 0x10;
				break;
			case TZPX:	/* zp, x */
				reg = 0x14;
				break;
			case TZPY:	/* zp, y is not a valid class-1 mode on 65C816 */
				if (cputype >= CPU_65C816)
					aerr(BADMODE);
				/* Fall through to ABS,Y on 6502/65C02 */
			case TABSY:	/*  abs, y */
				reg = 0x18;
				size = 2;
				break;
			case TABSX:	/* abs, x */
				reg = 0x1C;
				size = 2;
				break;
			case TZP_IND:	/* (dp) */
				require_cpu(CPU_65C02);
				reg = 0x11;	/* Slightly odd case */
				break;
			case TZP_INDL:	/* [dp] */
				require_cpu(CPU_65C816);
				reg = 0x06;
				break;
			case TALX_IND:	/* long,X */
				require_cpu(CPU_65C816);
				reg = 0x1E;
				size = 3;
				break;
			case TZPYL_IND:	/* [dp],Y */
				require_cpu(CPU_65C816);
				reg = 0x16;
				break;
			case TSR:	/* sr,S */
				require_cpu(CPU_65C816);
				reg = 0x02;
				break;
			case TSRY_IND: 	/* (sr,S),Y */
				require_cpu(CPU_65C816);
				reg = 0x12;
				break;
			case TABSL:	/* long absolute */
				require_cpu(CPU_65C816);
				size = 3;
				reg = 0x0E;
				break;
			default:
				aerr(BADMODE);
				break;
		}
		opcode &= 0xFF;
		opcode += reg;
		if (opcode == 0x89)	/* sta immediate */
			qerr(BADMODE);
		outab(opcode);
		if (size == 3)
			outral(&a1);
		else if (size == 2)
			outraw(&a1);
		else if (size == 1)
			outrab(&a1);
		break;
	case TCLASS2:
		getaddr(&a1);
		reg = class2_mask(opcode, a1.a_type, 0);
		if (reg == 0)
			aerr(BADMODE);
		outab(opcode | (reg << 2));
		if (reg == 1 || reg == 5)
			outrab(&a1);
		else if (reg == 3 || reg == 7)
			outraw(&a1);
		break;
	case TCLASS2A:
		/* Like class 2 but has unrelated accumulator encoding */
		getaddr(&a1);
		if ((a1.a_type & TMADDR) == TACCUM) {
			require_cpu(CPU_65C02);
			outab(opcode >> 8);
			break;
		}
		reg = class2_mask(opcode, a1.a_type, 0);
		/* No immediates */
		if (reg == 0)
			aerr(BADMODE);
		outab((opcode & 0xFF) | (reg << 2));
		if (reg == 1 || reg == 5)
			outrab(&a1);
		else if (reg == 3 || reg == 7)
			outraw(&a1);
		break;
	case TCLASS2Y:
		/* Like class 2 but has ,y not ,x forms (stx, ldx) */
		getaddr(&a1);
		reg = class2_mask(opcode, a1.a_type, 1);
		/* No stx #imm and no stx abs,y */
		if (opcode == 0x82 && (reg == 0 || reg == 7))
			aerr(BADMODE);
		outab(opcode | (reg << 2));
		if (reg == 0 && idx_size == 2)
			outraw(&a1);
		else if (reg == 0 || reg == 1 || reg == 5)
			outrab(&a1);
		else if (reg == 3 || reg == 7)
			outraw(&a1);
		break;
	case TIMM16:
		require_cpu(CPU_65C816);
		getaddr(&a1);
		constify(&a1);
		istuser(&a1);
		outab(opcode);
		outraw(&a1);
		break;
	case TSTZ:
		/* STZ has odd encodings but support abs, dp, ai,x dp,x */
		require_cpu(CPU_65C02);
		getaddr(&a1);
		switch(a1.a_type & TMADDR) {
		case TABSX:
			outab(0x9E);
			outraw(&a1);
			break;
		case TZPX:
			outab(0x74);
			outrab(&a1);
			break;
		case TZP:
			outab(0x64);
			outrab(&a1);
			break;
		case 0:
			if (!(a1.a_type & TMINDIR))
				qerr(BADMODE);
			outab(0x9C);
			outraw(&a1);
			break;
		default:
			qerr(BADMODE);
		}
		break;
	case TABDP:
		require_cpu(CPU_65C02);
		getaddr(&a1);
		switch(a1.a_type & TMADDR) {
		case 0:
			if (!(a1.a_type & TMINDIR))
				qerr(BADMODE);
			outab(opcode >> 8);
			outraw(&a1);
			break;
		case TZP:
			outab(opcode);
			outrab(&a1);
			break;
		default:
			qerr(BADMODE);
		}
		break;
	case TMVN:
		require_cpu(CPU_65C816);
		getexpr(&a1, 1);
		comma();
		getexpr(&a2, 1);
		if (!(a1.a_flags & (A_LOW|A_HIGH|A_BANK)) && a1.a_value > 255)
			qerr(RANGE);
		if (!(a2.a_flags & (A_LOW|A_HIGH|A_BANK)) && a2.a_value > 255)
			qerr(RANGE);
		outab(opcode);
		outrab(&a2);	/* destination bank first */
		outrab(&a1);	/* source bank second */
		break;
	case TPEI:
		require_cpu(CPU_65C816);
		getaddr(&a1);
		if ((a1.a_type & TMADDR) != TZP_IND)
			qerr(BADMODE);
		outab(opcode);
		outrab(&a1);
		break;
	case TREP:
		require_cpu(CPU_65C816);
		getaddr(&a1);
		if ((a1.a_type & (TMADDR|TMINDIR)) != 0)
			qerr(BADMODE);
		if (a1.a_value > 255)
			qerr(RANGE);
		outab(opcode);
		outab(a1.a_value);
		if (smart_mode && a1.a_segment == ABSOLUTE && a1.a_sym == NULL) {
			if (opcode == 0xC2) { /* REP: clear M(0x20)/X(0x10) -> 16-bit */
				if (a1.a_value & 0x20) acc_size = 2;
				if (a1.a_value & 0x10) idx_size = 2;
			} else { /* SEP: set M(0x20)/X(0x10) -> 8-bit */
				if (a1.a_value & 0x20) acc_size = 1;
				if (a1.a_value & 0x10) idx_size = 1;
			}
		}
		break;
	case TJML:
		require_cpu(CPU_65C816);
		c = getnb();
		if (c == '[') {
			getaddr(&a1);
			if (getnb() != ']')
				qerr(SQUARE_EXPECTED);
			if (a1.a_type != TZP && a1.a_type != (TUSER|TMINDIR))
				aerr(BADMODE);
			outab(0xDC);
			outraw(&a1);
			break;
		}
		unget(c);
		/* fall through to 24-bit long target */
	case TLONG:
		require_cpu(CPU_65C816);
		getaddr(&a1);
		if (a1.a_type != (TUSER|TMINDIR) && a1.a_type != TZP && (a1.a_type & TMADDR) != TABSL)
			aerr(BADMODE);
		outab(opcode);
		outral(&a1);
		break;
	default:
		aerr(SYNTAX_ERROR);
	}
	goto loop;
}
