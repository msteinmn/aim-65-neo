#include "ai.h"

#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>

volatile int g_ai_sigint = 0;

/* All large buffers live in static BSS so the 65C816 Bank-0 C stack stays tiny. */
static ai_cfg_t g_cfg;
static ai_msg_t g_msg;
static char     g_input[224];
static char     g_prompt[AI_MAX_PROMPT];
static char     g_cwd[AI_MAX_CWD];

static void on_sigint(int sig)
{
    (void)sig;
    g_ai_sigint = 1;
#ifndef AI_HOST_BUILD
    /* FUZIX / SysV signal() resets handler to SIG_DFL on delivery; re-arm. */
    signal(SIGINT, on_sigint);
#endif
}

static void install_sigint(void)
{
#ifdef AI_HOST_BUILD
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_sigint;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    sigaction(SIGINT, &sa, NULL);
#else
    signal(SIGINT, on_sigint);
#endif
}

static int parse_u32_str(const char *s, unsigned long *out)
{
    unsigned long v = 0UL;
    if (!s || *s < '0' || *s > '9')
        return 0;
    while (*s >= '0' && *s <= '9') {
        if (v > 429496728UL)
            return 0;
        v = v * 10UL + (unsigned long)(*s - '0');
        s++;
    }
    if (*s != '\0')
        return 0;
    *out = v;
    return 1;
}

static int parse_port_str(const char *s, uint16_t *out)
{
    unsigned long v = 0UL;
    if (!parse_u32_str(s, &v) || v == 0UL || v > 65535UL)
        return 0;
    *out = (uint16_t)v;
    return 1;
}

static void print_usage(void)
{
    static const char usage[] =
        "Usage: ai [options] [prompt...]\n"
        "Options:\n"
        "  -a, --agent          Enable local POSIX agent tools ([y/n/a/q] prompt)\n"
        "  -1, --once           Single-shot prompt (args or stdin), then exit\n"
        "  -m, --model <spec>   Model/provider (e.g. openrouter/free, ollama:llama3.2)\n"
        "  -H, --host <ip>      Proxy host (default 127.0.0.1)\n"
        "  -p, --port <num>     Proxy port (default 8799)\n"
        "  -w, --cols <num>     Terminal wrap width (default 80)\n"
        "  -r, --show-reasoning Display model reasoning tokens if available\n"
        "      --plain          Disable ANSI colors and Markdown styling\n"
        "  -y, --yes            Auto-approve all local agent tools without prompting\n"
        "  -N, --no-agent-md    Skip loading " AI_AGENT_MD_PATH " in agent mode\n"
        "  -h, --help           Show this help\n";
    ai_write_all(1, usage, sizeof(usage) - 1U);
}

static void print_repl_help(void)
{
    static const char help[] =
        "Commands:\n"
        "  /agent [on|off]  Toggle agent mode\n"
        "  /model [spec]    Show or switch backend (ollama, openrouter, <model>)\n"
        "  /clear           Clear conversation history\n"
        "  /compact         Trim older turns to save tokens\n"
        "  /status          Show provider, model, key status, and token counts\n"
        "  /cd <dir>        Change working directory and sync to proxy\n"
        "  /help            Show this command list\n"
        "  /quit            Exit (or press Ctrl-D)\n";
    ai_write_all(1, help, sizeof(help) - 1U);
}

static void parse_proxy_env(ai_cfg_t *cfg)
{
    const char *env = getenv("AI_PROXY");
    const char *colon;
    if (!env || !env[0])
        return;
    colon = strrchr(env, ':');
    if (colon && colon > env) {
        size_t hlen = (size_t)(colon - env);
        uint16_t p = 0;
        if (hlen >= sizeof(cfg->host))
            hlen = sizeof(cfg->host) - 1;
        memcpy(cfg->host, env, hlen);
        cfg->host[hlen] = '\0';
        if (parse_port_str(colon + 1, &p))
            cfg->port = p;
    } else {
        ai_copy_str(cfg->host, sizeof(cfg->host), env);
    }
}

static int parse_args(int argc, char **argv, ai_cfg_t *cfg, int *first_pos_arg)
{
    int i;
    ai_sbuf_t sb;
    *first_pos_arg = argc;

    for (i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (strcmp(a, "--") == 0) {
            *first_pos_arg = i + 1;
            break;
        }
        if (a[0] != '-' || a[1] == '\0') {
            *first_pos_arg = i;
            break;
        }
        if (strcmp(a, "-h") == 0 || strcmp(a, "--help") == 0) {
            print_usage();
            return 2;
        } else if (strcmp(a, "-a") == 0 || strcmp(a, "--agent") == 0) {
            cfg->agent_mode = 1;
        } else if (strcmp(a, "-1") == 0 || strcmp(a, "--once") == 0) {
            cfg->once_mode = 1;
        } else if (strcmp(a, "--plain") == 0) {
            cfg->plain = 1;
        } else if (strcmp(a, "-r") == 0 || strcmp(a, "--show-reasoning") == 0) {
            cfg->show_think = 1;
        } else if (strcmp(a, "-y") == 0 || strcmp(a, "--yes") == 0) {
            cfg->auto_yes = 1;
        } else if (strcmp(a, "-N") == 0 || strcmp(a, "--no-agent-md") == 0) {
            cfg->no_agent_md = 1;
        } else if (strcmp(a, "-m") == 0 || strcmp(a, "--model") == 0) {
            if (i + 1 >= argc) {
                ai_err_line(1, AI_CLR_NONE, a, ": requires an argument");
                return 1;
            }
            ai_copy_str(cfg->model, sizeof(cfg->model), argv[++i]);
        } else if (strcmp(a, "-H") == 0 || strcmp(a, "--host") == 0) {
            if (i + 1 >= argc) {
                ai_err_line(1, AI_CLR_NONE, a, ": requires an argument");
                return 1;
            }
            ai_copy_str(cfg->host, sizeof(cfg->host), argv[++i]);
        } else if (strcmp(a, "-p") == 0 || strcmp(a, "--port") == 0) {
            uint16_t pv = 0;
            if (i + 1 >= argc) {
                ai_err_line(1, AI_CLR_NONE, a, ": requires a port number");
                return 1;
            }
            if (!parse_port_str(argv[++i], &pv)) {
                ai_err_line(1, AI_CLR_NONE, "ai: ", "invalid port number (expected 1..65535)");
                return 1;
            }
            cfg->port = pv;
        } else if (strcmp(a, "-w") == 0 || strcmp(a, "--cols") == 0) {
            unsigned long cv = 0UL;
            if (i + 1 >= argc) {
                ai_err_line(1, AI_CLR_NONE, a, ": requires a column count");
                return 1;
            }
            if (!parse_u32_str(argv[++i], &cv) || cv < 20UL || cv > 200UL) {
                ai_err_line(1, AI_CLR_NONE, "ai: ", "invalid column width (expected 20..200)");
                return 1;
            }
            cfg->cols = (int)cv;
        } else {
            ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
            ai_sb_puts(&sb, "ai: unknown option '");
            ai_sb_puts(&sb, a);
            ai_sb_puts(&sb, "' (try ai --help)");
            ai_err_line(1, AI_CLR_NONE, "", sb.dst);
            return 1;
        }
    }
    return 0;
}

static size_t append_prompt(char *dst, size_t cap, size_t len, const char *src)
{
    while (src && *src && len + 1 < cap)
        dst[len++] = *src++;
    dst[len] = '\0';
    return len;
}

static void trim_trailing_ws(char *s)
{
    size_t n = strlen(s);
    while (n > 0 && (s[n - 1] == '\n' || s[n - 1] == '\r' || s[n - 1] == ' ' || s[n - 1] == '\t'))
        s[--n] = '\0';
}

static int run_turn(ai_cfg_t *cfg, const char *prompt)
{
    int truncated = 0;
    int rc;
    int saw_output = 0;
    int cancelled = 0;

    g_ai_sigint = 0;
    rc = ai_proto_send_user(prompt, &truncated);
    if (rc < 0) {
        ai_err_line(cfg->plain, AI_CLR_RED, "[ERR] ", "failed sending prompt to proxy");
        return 1;
    }
    if (truncated)
        ai_err_line(cfg->plain, AI_CLR_YEL, "[WARN] ", "prompt truncated to fit frame limit");

    ai_render_begin_turn();

    for (;;) {
        int mtype;

        if (g_ai_sigint && !cancelled) {
            g_ai_sigint = 0;
            cancelled = 1;
            (void)ai_proto_send_cancel();
        }

        mtype = ai_proto_recv(&g_msg);
        if (mtype == AI_MSG_ERR_INTR) {
            if (!cancelled) {
                g_ai_sigint = 0;
                cancelled = 1;
                (void)ai_proto_send_cancel();
                continue;
            }
            break;
        }
        if (mtype == AI_MSG_EOF || mtype == AI_MSG_ERR_IO) {
            if (saw_output)
                ai_render_end_turn();
            ai_err_line(cfg->plain, AI_CLR_RED, "[ERR] ", "connection closed by AI proxy");
            return 1;
        }

        if (mtype == AI_MSG_DELTA) {
            if (!cancelled) {
                ai_render_text(g_msg.s);
                saw_output = 1;
            }
        } else if (mtype == AI_MSG_THINK) {
            if (!cancelled && cfg->show_think) {
                ai_render_think(g_msg.s);
                saw_output = 1;
            }
        } else if (mtype == AI_MSG_TOOL) {
            int t_ok = 0;
            int t_rc = 1;
            int t_stat;
            if (cancelled)
                continue;
            if (saw_output) {
                ai_render_end_turn();
                saw_output = 0;
            }
            t_stat = ai_tools_execute(cfg, &g_msg, g_prompt, sizeof(g_prompt), &t_ok, &t_rc);
            if (t_stat == AI_TOOL_ABORT_TURN) {
                cancelled = 1;
                (void)ai_proto_send_cancel();
                continue;
            }
            if (ai_proto_send_tool_res(g_msg.id, t_ok, t_rc, g_prompt) < 0)
                return 1;
        } else if (mtype == AI_MSG_INFO) {
            if (saw_output)
                ai_render_end_turn();
            if (cancelled) {
                ai_err_line(cfg->plain, AI_CLR_YEL, "", "[cancelled]");
                return 0;
            }
            ai_err_line(cfg->plain, AI_CLR_CYN, "[INFO] ", g_msg.s);
            return 0;
        } else if (mtype == AI_MSG_ERR) {
            if (cancelled)
                continue;
            if (saw_output)
                ai_render_end_turn();
            if (g_msg.code > 0) {
                ai_sbuf_t hb;
                ai_sb_init(&hb, g_ai_tmp, sizeof(g_ai_tmp));
                ai_sb_puts(&hb, "[ERR ");
                ai_sb_put_long(&hb, (long)g_msg.code);
                ai_sb_puts(&hb, "] ");
                ai_err_line(cfg->plain, AI_CLR_RED, hb.dst, g_msg.s);
            } else {
                ai_err_line(cfg->plain, AI_CLR_RED, "[ERR] ", g_msg.s);
            }
            return 4;
        } else if (mtype == AI_MSG_DONE) {
            if (cancelled)
                continue;
            ai_render_end_turn();
            if (!cfg->plain && !cfg->once_mode) {
                ai_sbuf_t sb;
                ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
                ai_sb_putc(&sb, '[');
                ai_sb_put_long(&sb, g_msg.in_tok);
                ai_sb_putc(&sb, '+');
                ai_sb_put_long(&sb, g_msg.out_tok);
                ai_sb_puts(&sb, " tok | ");
                ai_sb_put_long(&sb, g_msg.ms);
                ai_sb_puts(&sb, "ms | ");
                ai_sb_puts(&sb, g_msg.model[0] ? g_msg.model : "?");
                ai_sb_putc(&sb, ']');
                ai_err_line(cfg->plain, AI_CLR_DIM, "", sb.dst);
            }
            return 0;
        }
    }

    if (saw_output)
        ai_render_end_turn();
    if (cancelled)
        ai_err_line(cfg->plain, AI_CLR_YEL, "", "[cancelled]");
    return cancelled ? 0 : 1;
}

static int run_cmd_and_print(const ai_cfg_t *cfg, const char *op, const char *arg)
{
    int mtype;
    if (ai_proto_send_cmd(op, arg) < 0) {
        ai_err_line(cfg->plain, AI_CLR_RED, "[ERR] ", "proxy send failed");
        return 1;
    }
    for (;;) {
        mtype = ai_proto_recv(&g_msg);
        if (mtype == AI_MSG_ERR_INTR) {
            g_ai_sigint = 0;
            continue;
        }
        break;
    }
    if (mtype == AI_MSG_INFO) {
        ai_err_line(cfg->plain, AI_CLR_CYN, "", g_msg.s);
        return 0;
    }
    if (mtype == AI_MSG_ERR) {
        ai_err_line(cfg->plain, AI_CLR_RED, "[ERR] ", g_msg.s);
        return 1;
    }
    ai_err_line(cfg->plain, AI_CLR_RED, "[ERR] ", "connection closed by AI proxy");
    return 1;
}

static void send_agent_md(ai_cfg_t *cfg)
{
    int fd;
    unsigned long total = 0UL;
    ssize_t n;
    ai_sbuf_t sb;

    if (cfg->no_agent_md || cfg->agent_md_sent)
        return;
    fd = open(AI_AGENT_MD_PATH, O_RDONLY);
    if (fd < 0) {
        ai_err_line(cfg->plain, AI_CLR_YEL, "[AI] ",
                    AI_AGENT_MD_PATH " not found (skipped)");
        return;
    }
    if (ai_proto_send_cmd("ctx_reset", AI_AGENT_MD_PATH) < 0 ||
        ai_proto_recv(&g_msg) != AI_MSG_INFO) {
        close(fd);
        ai_err_line(cfg->plain, AI_CLR_YEL, "[AI] ",
                    "proxy rejected " AI_AGENT_MD_PATH " (skipped)");
        return;
    }
    while (total < AI_AGENT_MD_MAX) {
        size_t want = 320U;
        if (total + want > AI_AGENT_MD_MAX)
            want = (size_t)(AI_AGENT_MD_MAX - total);
        n = read(fd, g_msg.s, want);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        if (n == 0)
            break;
        g_msg.s[n] = '\0';
        if (ai_proto_send_cmd("ctx_add", g_msg.s) < 0 ||
            ai_proto_recv(&g_msg) != AI_MSG_INFO) {
            close(fd);
            ai_err_line(cfg->plain, AI_CLR_YEL, "[AI] ",
                        "send failed: " AI_AGENT_MD_PATH);
            return;
        }
        total += (unsigned long)n;
    }
    close(fd);
    if (ai_proto_send_cmd("ctx_done", "") < 0 ||
        ai_proto_recv(&g_msg) != AI_MSG_INFO) {
        ai_err_line(cfg->plain, AI_CLR_YEL, "[AI] ",
                    "send failed: " AI_AGENT_MD_PATH);
        return;
    }
    cfg->agent_md_sent = 1;
    ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
    ai_sb_puts(&sb, "Loaded & sent " AI_AGENT_MD_PATH " (");
    ai_sb_put_ulong(&sb, total);
    ai_sb_puts(&sb, "B)");
    ai_err_line(cfg->plain, AI_CLR_DIM, "[AI] ", sb.dst);
}

static int handle_slash(ai_cfg_t *cfg, char *line)
{
    char *sp = strchr(line, ' ');
    char *arg = "";
    ai_sbuf_t sb;

    if (sp) {
        *sp++ = '\0';
        while (*sp == ' ' || *sp == '\t')
            sp++;
        arg = sp;
    }

    if (strcmp(line, "/quit") == 0 || strcmp(line, "/exit") == 0 || strcmp(line, "/q") == 0) {
        return 1;
    } else if (strcmp(line, "/help") == 0 || strcmp(line, "/?") == 0) {
        print_repl_help();
    } else if (strcmp(line, "/clear") == 0) {
        (void)run_cmd_and_print(cfg, "clear", "");
    } else if (strcmp(line, "/compact") == 0) {
        (void)run_cmd_and_print(cfg, "compact", "");
    } else if (strcmp(line, "/status") == 0) {
        (void)run_cmd_and_print(cfg, "status", "");
    } else if (strcmp(line, "/model") == 0) {
        (void)run_cmd_and_print(cfg, "model", arg);
    } else if (strcmp(line, "/agent") == 0) {
        if (ai_streq_nocase(arg, "on") || strcmp(arg, "1") == 0) {
            cfg->agent_mode = 1;
            (void)run_cmd_and_print(cfg, "mode", "agent");
            send_agent_md(cfg);
        } else if (ai_streq_nocase(arg, "off") || strcmp(arg, "0") == 0) {
            cfg->agent_mode = 0;
            (void)run_cmd_and_print(cfg, "mode", "chat");
        } else {
            ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
            ai_sb_puts(&sb, "Agent mode is ");
            ai_sb_puts(&sb, cfg->agent_mode ? "on" : "off");
            ai_sb_puts(&sb, " (use /agent on or /agent off)\n");
            ai_write_all(1, sb.dst, sb.len);
        }
    } else if (strcmp(line, "/cd") == 0) {
        if (!arg[0]) {
            ai_write_all(1, g_cwd, strlen(g_cwd));
            ai_write_all(1, "\n", 1U);
        } else if (chdir(arg) < 0) {
            ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
            ai_sb_put_errno(&sb, "cd", errno);
            ai_err_line(cfg->plain, AI_CLR_RED, "", sb.dst);
        } else {
            if (!getcwd(g_cwd, (int)sizeof(g_cwd)))
                ai_copy_str(g_cwd, sizeof(g_cwd), arg);
            (void)run_cmd_and_print(cfg, "cwd", g_cwd);
        }
    } else {
        ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
        ai_sb_puts(&sb, "Unknown command: ");
        ai_sb_puts(&sb, line);
        ai_sb_puts(&sb, " (try /help)\n");
        ai_write_all(1, sb.dst, sb.len);
    }
    return 0;
}

int main(int argc, char **argv)
{
    int first_pos = argc;
    int parse_rc;
    int sfd;
    int exit_rc = 0;
    size_t plen = 0;
    int i;
    ai_sbuf_t sb;

    memset(&g_cfg, 0, sizeof(g_cfg));
    ai_copy_str(g_cfg.host, sizeof(g_cfg.host), AI_DEFAULT_HOST);
    g_cfg.port = AI_DEFAULT_PORT;
    g_cfg.cols = AI_DEFAULT_COLS;
    g_cfg.stdin_tty = isatty(0);
    g_cfg.stdout_tty = isatty(1);

    parse_proxy_env(&g_cfg);

    parse_rc = parse_args(argc, argv, &g_cfg, &first_pos);
    if (parse_rc == 2)
        return 0;
    if (parse_rc != 0)
        return 1;

    if (!g_cfg.stdout_tty)
        g_cfg.plain = 1;
    if (!g_cfg.stdin_tty)
        g_cfg.once_mode = 1;

    g_prompt[0] = '\0';
    for (i = first_pos; i < argc; i++) {
        if (i > first_pos)
            plen = append_prompt(g_prompt, sizeof(g_prompt), plen, " ");
        plen = append_prompt(g_prompt, sizeof(g_prompt), plen, argv[i]);
    }
    if (!g_cfg.stdin_tty) {
        ssize_t n;
        if (plen > 0)
            plen = append_prompt(g_prompt, sizeof(g_prompt), plen, "\n");
        while (plen + 1 < sizeof(g_prompt)) {
            size_t want = sizeof(g_ai_tmp) - 1U;
            if (want > sizeof(g_prompt) - 1U - plen)
                want = sizeof(g_prompt) - 1U - plen;
            n = read(0, g_ai_tmp, want);
            if (n < 0) {
                if (errno == EINTR)
                    continue;
                break;
            }
            if (n == 0)
                break;
            g_ai_tmp[n] = '\0';
            plen = append_prompt(g_prompt, sizeof(g_prompt), plen, g_ai_tmp);
        }
    }
    trim_trailing_ws(g_prompt);

    if (g_cfg.once_mode && g_prompt[0] == '\0') {
        ai_err_line(1, AI_CLR_NONE, "ai: ", "empty prompt for -1 mode");
        return 1;
    }

    if (!getcwd(g_cwd, (int)sizeof(g_cwd)))
        ai_copy_str(g_cwd, sizeof(g_cwd), "/");

    ai_render_init(g_cfg.cols, g_cfg.plain);
    install_sigint();

    sfd = ai_connect(g_cfg.host, g_cfg.port);
    if (sfd < 0) {
        ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
        ai_sb_puts(&sb, "ai: cannot connect to host proxy ");
        ai_sb_puts(&sb, g_cfg.host);
        ai_sb_putc(&sb, ':');
        ai_sb_put_ulong(&sb, (unsigned long)g_cfg.port);
        ai_sb_puts(&sb, " (is neo_term.py or ai_proxy.py running?)");
        ai_err_line(1, AI_CLR_NONE, "", sb.dst);
        return 2;
    }
    ai_proto_init(sfd);

    if (ai_proto_send_hello(&g_cfg, g_cwd) < 0 || ai_proto_recv(&g_msg) != AI_MSG_READY) {
        ai_err_line(1, AI_CLR_NONE, "ai: ", "handshake with host AI proxy failed");
        close(sfd);
        return 3;
    }

    if (!g_cfg.once_mode) {
        ai_sb_init(&sb, g_ai_tmp, sizeof(g_ai_tmp));
        ai_sb_puts(&sb, "[AI] ");
        ai_sb_puts(&sb, g_msg.provider[0] ? g_msg.provider : "?");
        ai_sb_puts(&sb, " / ");
        ai_sb_puts(&sb, g_msg.model[0] ? g_msg.model : "?");
        ai_sb_puts(&sb, " (");
        ai_sb_puts(&sb, g_msg.mode[0] ? g_msg.mode : "chat");
        ai_sb_puts(&sb, ") | /help for commands");
        ai_err_line(g_cfg.plain, AI_CLR_GRN, "", sb.dst);
        if (!g_msg.key_ok) {
            ai_err_line(
                g_cfg.plain, AI_CLR_YEL, "[KEY] ",
                "No API key set on host. Enter it in the Web Terminal AI dialog or run /model ollama."
            );
        } else if (strcmp(g_msg.provider, "openrouter") == 0 && strstr(g_msg.model, "free") != NULL) {
            ai_err_line(
                g_cfg.plain, AI_CLR_DIM, "",
                "Note: free OpenRouter providers may log prompts; avoid sending secrets."
            );
        }
    }

    if (g_cfg.agent_mode)
        send_agent_md(&g_cfg);

    if (g_prompt[0] != '\0') {
        exit_rc = run_turn(&g_cfg, g_prompt);
        if (g_cfg.once_mode) {
            (void)ai_proto_send_bye();
            close(sfd);
            return exit_rc;
        }
    }

    /* Interactive REPL */
    for (;;) {
        int rrc;
        g_ai_sigint = 0;
        if (!g_cfg.plain)
            ai_write_all(1, "\x1b[32mai>\x1b[0m ", 13U);
        else
            ai_write_all(1, "ai> ", 4U);

        rrc = ai_read_line_stdin(g_input, sizeof(g_input));
        if (rrc == AI_MSG_ERR_INTR) {
            g_ai_sigint = 0;
            ai_write_all(1, "\n", 1U);
            continue;
        }
        if (rrc <= 0) {
            ai_write_all(1, "\n", 1U);
            break;
        }
        trim_trailing_ws(g_input);
        if (g_input[0] == '\0')
            continue;
        if (g_input[0] == '/') {
            if (handle_slash(&g_cfg, g_input))
                break;
            continue;
        }
        (void)run_turn(&g_cfg, g_input);
    }

    (void)ai_proto_send_bye();
    close(sfd);
    return 0;
}
