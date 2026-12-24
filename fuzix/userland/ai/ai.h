#ifndef AIM65_FUZIX_AI_H
#define AIM65_FUZIX_AI_H

#include <stddef.h>
#include <stdint.h>

#define AI_PROTO_VERSION    1
#define AI_DEFAULT_HOST     "127.0.0.1"
#define AI_DEFAULT_PORT     8799U
#define AI_DEFAULT_COLS     80
#ifndef AI_AGENT_MD_PATH
#define AI_AGENT_MD_PATH    "/etc/Agent.md"
#endif
#define AI_AGENT_MD_MAX     16384UL

/* Tuned for single-bank 64 KB 0x80A8 binary with >5 KB execve stack/env headroom below 0xF000. */
#define AI_MAX_LINE         2048
#define AI_MAX_PROMPT       1024
#define AI_MAX_TEXT         1024
#define AI_MAX_TEXT2        512
#define AI_MAX_ID           36
#define AI_MAX_NAME         24
#define AI_MAX_MODEL        80
#define AI_MAX_CWD          128
#define AI_MAX_HOST         64

/* Message type codes returned by ai_proto_recv(). */
#define AI_MSG_EOF          0
#define AI_MSG_ERR_IO      -1
#define AI_MSG_ERR_INTR    -2
#define AI_MSG_READY        1
#define AI_MSG_DELTA        2
#define AI_MSG_THINK        3
#define AI_MSG_TOOL         4
#define AI_MSG_DONE         5
#define AI_MSG_INFO         6
#define AI_MSG_ERR          7
#define AI_MSG_UNKNOWN      8

/* ANSI color ids for shared fd-2 diagnostic writer. */
#define AI_CLR_NONE         0
#define AI_CLR_RED          1
#define AI_CLR_GRN          2
#define AI_CLR_YEL          3
#define AI_CLR_CYN          4
#define AI_CLR_DIM          5

/* Session-level "always approve" bitmask flags. */
#define AI_APPROVE_SHELL    0x01
#define AI_APPROVE_WRITE    0x02
#define AI_APPROVE_EDIT     0x04

/* Return codes from ai_tools_execute(). */
#define AI_TOOL_DONE        0
#define AI_TOOL_ABORT_TURN  1

typedef struct ai_sbuf {
    char  *dst;
    size_t cap;
    size_t len;
    int    truncated;
} ai_sbuf_t;

typedef struct ai_msg {
    int  type;
    int  key_ok;
    int  code;
    long in_tok;
    long out_tok;
    long ms;
    long start_line;
    int  max_lines;
    char provider[24];
    char model[AI_MAX_MODEL];
    char mode[16];
    char id[AI_MAX_ID];
    char name[AI_MAX_NAME];
    char path[AI_MAX_CWD];
    char s[AI_MAX_TEXT];    /* delta/info/err "s", tool "cmd"/"text"/"old" */
    char s2[AI_MAX_TEXT2];  /* tool "new" (for edit_file) */
} ai_msg_t;

typedef struct ai_cfg {
    char     host[AI_MAX_HOST];
    uint16_t port;
    char     model[AI_MAX_MODEL];
    int      agent_mode;
    int      once_mode;
    int      plain;
    int      show_think;
    int      auto_yes;
    int      no_agent_md;
    int      agent_md_sent;
    int      approve_mask;
    int      cols;
    int      stdout_tty;
    int      stdin_tty;
} ai_cfg_t;

/* ai_proto.c: shared string/buffer/I-O/protocol helpers (zero stdio usage) */
int   ai_streq_nocase(const char *a, const char *b);
void  ai_copy_str(char *dst, size_t cap, const char *src);
void  ai_sb_init(ai_sbuf_t *sb, char *dst, size_t cap);
void  ai_sb_putc(ai_sbuf_t *sb, char c);
void  ai_sb_puts(ai_sbuf_t *sb, const char *s);
void  ai_sb_put_long(ai_sbuf_t *sb, long v);
void  ai_sb_put_ulong(ai_sbuf_t *sb, unsigned long v);
void  ai_sb_put_errno(ai_sbuf_t *sb, const char *prefix, int err);
void  ai_write_all(int fd, const char *buf, size_t len);
int   ai_read_line_stdin(char *dst, size_t cap);
void  ai_err_raw(int plain, int clr, const char *text, int newline);
void  ai_err_line(int plain, int clr, const char *prefix, const char *text);

int   ai_connect(const char *host, uint16_t port);
void  ai_proto_init(int fd);
int   ai_proto_get_fd(void);
char *ai_proto_scratch(size_t *cap_out);
int   ai_proto_send_hello(const ai_cfg_t *cfg, const char *cwd);
int   ai_proto_send_user(const char *text, int *truncated_out);
int   ai_proto_send_cmd(const char *op, const char *arg);
int   ai_proto_send_tool_res(const char *id, int ok, int rc, const char *out);
int   ai_proto_send_cancel(void);
int   ai_proto_send_bye(void);
int   ai_proto_recv(ai_msg_t *msg);

/* ai_render.c */
void ai_render_init(int cols, int plain);
void ai_render_begin_turn(void);
void ai_render_text(const char *s);
void ai_render_think(const char *s);
void ai_render_end_turn(void);

/* ai_tools.c */
int  ai_tools_execute(ai_cfg_t *cfg, const ai_msg_t *req,
                      char *out, size_t out_cap,
                      int *ok_out, int *rc_out);

/* ai_proto.c */
extern char g_ai_tmp[256];

/* ai_main.c */
extern volatile int g_ai_sigint;

#endif /* AIM65_FUZIX_AI_H */
