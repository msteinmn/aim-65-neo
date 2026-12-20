#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <pwd.h>
#include <signal.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#include <utmp.h>

#ifndef O_NOCTTY
#define O_NOCTTY 0
#endif

#define MAX_TAB_ENTRIES 12
#define NEO_TIOC_CARRIER 0x004EU
#define MAX_CMD_ARGS    12
#define LINE_BUF_MAX    160

enum action_type {
    ACT_OFF = 0,
    ACT_SYSINIT,
    ACT_BOOTWAIT,
    ACT_ONCE,
    ACT_RESPAWN,
    ACT_ONDEMAND
};

struct tab_entry {
    char id[4];
    enum action_type action;
    char cmd[LINE_BUF_MAX];
    pid_t pid;
    uint8_t tty_minor;
    bool ran_once;
};

static struct tab_entry tab[MAX_TAB_ENTRIES];
static int tab_count = 0;
static volatile sig_atomic_t got_hup = 0;
static volatile sig_atomic_t got_usr1 = 0;

static void on_hup(int sig)
{
    (void)sig;
    got_hup = 1;
    signal(SIGHUP, on_hup);
}

static void on_usr1(int sig)
{
    (void)sig;
    got_usr1 = 1;
    signal(SIGUSR1, on_usr1);
}

static int query_tty_carrier(void)
{
    int fd = open("/dev/tty1", O_RDONLY | O_NDELAY | O_NOCTTY, 0);
    int mask = 0;
    if (fd >= 0) {
        mask = ioctl(fd, NEO_TIOC_CARRIER, 0);
        close(fd);
        if (mask < 0)
            mask = 0;
    }
    return mask;
}

static void out_str(const char *s)
{
    if (s && *s)
        write(1, s, strlen(s));
}

static void show_file(const char *path)
{
    char buf[128];
    int fd = open(path, O_RDONLY);
    int n;
    if (fd < 0)
        return;
    while ((n = read(fd, buf, sizeof(buf))) > 0)
        write(1, buf, (size_t)n);
    close(fd);
}

static void trim_line(char *s)
{
    size_t len = strlen(s);
    while (len > 0 && (s[len - 1] == '\n' || s[len - 1] == '\r' ||
                       s[len - 1] == ' ' || s[len - 1] == '\t')) {
        s[--len] = '\0';
    }
}

static void utmp_record(short ut_type, pid_t pid, const char *tty_path,
                        const char *id_str, const char *user, const char *host)
{
    struct utmp u;
    memset(&u, 0, sizeof(u));
    u.ut_type = ut_type;
    u.ut_pid = pid;
    if (tty_path) {
        const char *base = strncmp(tty_path, "/dev/", 5) == 0 ? tty_path + 5 : tty_path;
        strncpy(u.ut_line, base, UT_LINESIZE - 1);
    }
    if (id_str) {
        u.ut_id[0] = id_str[0];
        u.ut_id[1] = id_str[1] ? id_str[1] : '\0';
    }
    u.ut_time = time(NULL);
    if (user)
        strncpy(u.ut_user, user, UT_NAMESIZE - 1);
    if (host)
        strncpy(u.ut_host, host, UT_HOSTSIZE - 1);
    setutent();
    pututline(&u);
    endutent();
}

static int split_cmd_args(char *cmd_copy, char **argv_out, int max_args)
{
    int argc = 0;
    char *p = cmd_copy;
    while (*p && argc < max_args - 1) {
        while (*p == ' ' || *p == '\t')
            p++;
        if (!*p)
            break;
        argv_out[argc++] = p;
        while (*p && *p != ' ' && *p != '\t')
            p++;
        if (*p)
            *p++ = '\0';
    }
    argv_out[argc] = NULL;
    return argc;
}

static void configure_tty(int fd, bool clocal, bool rtscts)
{
    struct termios tio;
    memset(&tio, 0, sizeof(tio));
    if (tcgetattr(fd, &tio) != 0) {
        tio.c_cflag = B115200 | CS8 | CREAD | HUPCL;
    }
    tio.c_iflag = ICRNL | IXON;
    tio.c_oflag = OPOST | ONLCR;
    tio.c_cflag &= ~(CLOCAL | CRTSCTS | CSIZE | PARENB);
    tio.c_cflag |= (B115200 | CS8 | CREAD | HUPCL);
    if (clocal)
        tio.c_cflag |= CLOCAL;
    if (rtscts)
        tio.c_cflag |= CRTSCTS;
    tio.c_lflag = ISIG | ICANON | ECHO | ECHOE | ECHOK;
    tio.c_cc[VEOF] = 0x04;
    tio.c_cc[VERASE] = 0x7f;
    tio.c_cc[VINTR] = 0x03;
    tio.c_cc[VKILL] = 0x15;
    tio.c_cc[VQUIT] = 0x1c;
    tcsetattr(fd, TCSANOW, &tio);
}

static char *read_pass_line(const char *prompt, bool echo_on)
{
    static char pwbuf[64];
    int fd = open("/dev/tty", O_RDWR);
    struct termios orig, raw_pw;
    bool have_tio = false;
    bool eof_hit = false;
    size_t idx = 0;

    if (fd < 0)
        fd = 0;
    out_str(prompt);
    if (!echo_on && tcgetattr(fd, &orig) == 0) {
        have_tio = true;
        raw_pw = orig;
        raw_pw.c_lflag &= ~(ECHO | ECHOE | ECHOK);
        tcsetattr(fd, TCSANOW, &raw_pw);
    }

    for (;;) {
        char ch;
        ssize_t r = read(fd, &ch, 1);
        if (r <= 0) {
            if (r < 0 && errno == EINTR)
                continue;
            pwbuf[0] = '\0';
            eof_hit = true;
            break;
        }
        if (ch == '\r' || ch == '\n')
            break;
        if (ch == '\b' || ch == 0x7f) {
            if (idx > 0)
                idx--;
            continue;
        }
        if (idx + 1 < sizeof(pwbuf)) {
            pwbuf[idx++] = ch;
        }
    }
    pwbuf[idx] = '\0';

    if (have_tio)
        tcsetattr(fd, TCSANOW, &orig);
    if (!echo_on)
        out_str("\r\n");
    if (fd > 2)
        close(fd);
    return eof_hit ? NULL : pwbuf;
}

static int run_login_session(const char *autologin_user, const char *tty_path,
                             const char *id_str, const char *host)
{
    char name_buf[32];
    char salt[3];
    const char *pw_plain;
    const char *pw_hash;
    struct passwd *pwd = NULL;
    char sh_arg0[32];
    char *sh_argv[3];
    char *sh_envp[7];
    char env_home[80];
    char env_user[48];
    char env_logname[48];
    char env_shell[80];
    const char *slash;

    utmp_record(LOGIN_PROCESS, getpid(), tty_path, id_str, "", host);

    if (autologin_user && *autologin_user) {
        pwd = getpwnam(autologin_user);
        if (!pwd) {
            out_str("login: unknown autologin user\r\n");
            return 1;
        }
    } else {
        for (;;) {
            char *u = read_pass_line("login: ", true);
            if (!u)
                return 0;
            if (!*u)
                continue;
            strncpy(name_buf, u, sizeof(name_buf) - 1);
            name_buf[sizeof(name_buf) - 1] = '\0';
            pwd = getpwnam(name_buf);
            pw_plain = "";
            if (!pwd || (pwd->pw_passwd && pwd->pw_passwd[0])) {
                pw_plain = read_pass_line("Password: ", false);
                if (!pw_plain)
                    return 0;
            }

            if (pwd) {
                if (!pwd->pw_passwd || !pwd->pw_passwd[0]) {
                    break;
                }
                salt[0] = pwd->pw_passwd[0];
                salt[1] = pwd->pw_passwd[1] ? pwd->pw_passwd[1] : 'a';
                salt[2] = '\0';
                pw_hash = crypt((char *)pw_plain, salt);
                if (pw_hash && strcmp(pw_hash, pwd->pw_passwd) == 0)
                    break;
            } else {
                (void)crypt("x", "ZZ");
            }
            out_str("Login incorrect\r\n");
            sleep(1);
        }
    }

    utmp_record(USER_PROCESS, getpid(), tty_path, id_str, pwd->pw_name, host);
    (void)initgroups(pwd->pw_name, pwd->pw_gid);
    (void)fchown(0, pwd->pw_uid, pwd->pw_gid);
    if (setgid(pwd->pw_gid) != 0 || setuid(pwd->pw_uid) != 0) {
        out_str("login: permission error\r\n");
        return 1;
    }

    signal(SIGINT, SIG_DFL);
    signal(SIGQUIT, SIG_DFL);
    signal(SIGTERM, SIG_DFL);

    if (pwd->pw_dir && *pwd->pw_dir && chdir(pwd->pw_dir) != 0)
        chdir("/");

    show_file("/etc/motd");

    snprintf(env_home, sizeof(env_home), "HOME=%s",
             (pwd->pw_dir && *pwd->pw_dir) ? pwd->pw_dir : "/");
    snprintf(env_user, sizeof(env_user), "USER=%s", pwd->pw_name);
    snprintf(env_logname, sizeof(env_logname), "LOGNAME=%s", pwd->pw_name);
    snprintf(env_shell, sizeof(env_shell), "SHELL=%s",
             (pwd->pw_shell && *pwd->pw_shell) ? pwd->pw_shell : "/bin/fsh");

    sh_envp[0] = "PATH=/bin:/usr/bin:.";
    sh_envp[1] = "TERM=vt100";
    sh_envp[2] = env_home;
    sh_envp[3] = env_user;
    sh_envp[4] = env_logname;
    sh_envp[5] = env_shell;
    sh_envp[6] = NULL;

    slash = strrchr(env_shell + 6, '/');
    snprintf(sh_arg0, sizeof(sh_arg0), "-%s", slash ? (slash + 1) : (env_shell + 6));
    sh_argv[0] = sh_arg0;
    sh_argv[1] = NULL;

    execve(env_shell + 6, sh_argv, sh_envp);
    execve("/bin/fsh", sh_argv, sh_envp);
    execve("/bin/sh", sh_argv, sh_envp);
    out_str("login: cannot exec shell\r\n");
    return 1;
}

static int run_getty_child(int argc, char **argv, const char *id_str)
{
    const char *tty_path = "/dev/tty1";
    const char *autologin = NULL;
    const char *host = "neo";
    bool clocal = false;
    bool rtscts = false;
    bool no_issue = false;
    int i = 1;
    int fd;

    while (i < argc && argv[i][0] == '-') {
        if (strcmp(argv[i], "-L") == 0) {
            clocal = true;
        } else if (strcmp(argv[i], "-h") == 0) {
            rtscts = true;
        } else if (strcmp(argv[i], "-i") == 0) {
            no_issue = true;
        } else if (strcmp(argv[i], "-a") == 0 && i + 1 < argc) {
            autologin = argv[++i];
        } else if (strcmp(argv[i], "-H") == 0 && i + 1 < argc) {
            host = argv[++i];
        } else if (strcmp(argv[i], "-t") == 0 && i + 1 < argc) {
            (void)atoi(argv[++i]);
        }
        i++;
    }
    if (i < argc)
        tty_path = argv[i];

    close(0);
    close(1);
    close(2);
    setpgrp();
    setpgid(0, 0);

    /* Open blocking; tty1 has carrier high by default, tty2..tty4 wait for MUX carrier */
    fd = open(tty_path, O_RDWR);
    if (fd < 0) {
        sleep(5);
        return 1;
    }
    if (fd != 0) {
        dup2(fd, 0);
        close(fd);
    }
    dup2(0, 1);
    dup2(0, 2);

    configure_tty(0, clocal, rtscts);
    if (!no_issue)
        show_file("/etc/issue");

    return run_login_session(autologin, tty_path, id_str, host);
}

static void load_inittab(void)
{
    FILE *fp = fopen("/etc/inittab", "r");
    char line[LINE_BUF_MAX + 32];

    tab_count = 0;
    if (!fp) {
        /* Fallback defaults when /etc/inittab is absent */
        strncpy(tab[0].id, "01", 3);
        tab[0].action = ACT_RESPAWN;
        snprintf(tab[0].cmd, sizeof(tab[0].cmd), "getty -L -h /dev/tty1");
        tab_count = 1;
        return;
    }

    while (tab_count < MAX_TAB_ENTRIES && fgets(line, sizeof(line), fp)) {
        char *f1, *f2, *f3, *f4;
        trim_line(line);
        if (!line[0] || line[0] == '#')
            continue;
        f1 = line;
        f2 = strchr(f1, ':');
        if (!f2) continue;
        *f2++ = '\0';
        f3 = strchr(f2, ':');
        if (!f3) continue;
        *f3++ = '\0';
        f4 = strchr(f3, ':');
        if (!f4) continue;
        *f4++ = '\0';

        memset(&tab[tab_count], 0, sizeof(tab[tab_count]));
        strncpy(tab[tab_count].id, f1, sizeof(tab[tab_count].id) - 1);
        if (strcmp(f3, "sysinit") == 0)
            tab[tab_count].action = ACT_SYSINIT;
        else if (strcmp(f3, "bootwait") == 0)
            tab[tab_count].action = ACT_BOOTWAIT;
        else if (strcmp(f3, "once") == 0)
            tab[tab_count].action = ACT_ONCE;
        else if (strcmp(f3, "respawn") == 0)
            tab[tab_count].action = ACT_RESPAWN;
        else if (strcmp(f3, "ondemand") == 0)
            tab[tab_count].action = ACT_ONDEMAND;
        else if (strcmp(f3, "off") == 0)
            tab[tab_count].action = ACT_OFF;
        else
            continue;

        strncpy(tab[tab_count].cmd, f4, sizeof(tab[tab_count].cmd) - 1);
        {
            const char *tp = strstr(tab[tab_count].cmd, "/dev/tty");
            if (tp && tp[8] >= '1' && tp[8] <= '9')
                tab[tab_count].tty_minor = (uint8_t)atoi(tp + 8);
        }
        tab_count++;
    }
    fclose(fp);
}

static pid_t spawn_entry(struct tab_entry *ent, bool wait_exit)
{
    char cmd_copy[LINE_BUF_MAX];
    char *cargv[MAX_CMD_ARGS];
    char *envp[4];
    pid_t pid;

    strncpy(cmd_copy, ent->cmd, sizeof(cmd_copy) - 1);
    cmd_copy[sizeof(cmd_copy) - 1] = '\0';
    int cargc = split_cmd_args(cmd_copy, cargv, MAX_CMD_ARGS);
    if (cargc == 0)
        return -1;

    pid = fork();
    if (pid < 0)
        return -1;
    if (pid == 0) {
        signal(SIGHUP, SIG_DFL);
        signal(SIGCHLD, SIG_DFL);
        signal(SIGUSR1, SIG_DFL);
        if (strcmp(cargv[0], "getty") == 0) {
            _exit(run_getty_child(cargc, cargv, ent->id));
        }
        envp[0] = "PATH=/bin:/usr/bin:.";
        envp[1] = "TERM=vt100";
        envp[2] = NULL;
        execve(cargv[0], cargv, envp);
        _exit(127);
    }

    ent->pid = pid;
    ent->ran_once = true;
    if (wait_exit) {
        int st = 0;
        while (waitpid(pid, &st, 0) < 0) {
            if (errno != EINTR)
                break;
        }
        ent->pid = 0;
    }
    return pid;
}

static void remount_root_rw_and_setup(void)
{
    char dev[16] = "/dev/hda1";
    int p, fd;

    for (p = 0; p < 4; p++) {
        dev[8] = (char)('1' + p);
        if (remount(dev, 0) == 0) {
            fd = open("/etc/mtab", O_WRONLY | O_CREAT | O_TRUNC, 0644);
            if (fd >= 0) {
                char mline[40];
                snprintf(mline, sizeof(mline), "%s / fuzix rw 0 0\n", dev);
                write(fd, mline, strlen(mline));
                close(fd);
            }
            break;
        }
    }

    /* Ensure /var/run/utmp exists */
    mkdir("/var", 0755);
    mkdir("/var/run", 0755);
    fd = open("/var/run/utmp", O_RDWR | O_CREAT, 0644);
    if (fd >= 0)
        close(fd);
}

int main(int argc, char **argv)
{
    const char *prog = (argc > 0 && argv[0]) ? argv[0] : "/init";
    const char *base = strrchr(prog, '/');
    base = base ? (base + 1) : prog;

    /* Standalone /bin/login invocation */
    if (strcmp(base, "login") == 0) {
        const char *uarg = (argc > 1) ? argv[1] : NULL;
        const char *tname = ttyname(0);
        return run_login_session(uarg, tname ? tname : "/dev/tty1", "lg", "neo");
    }

    /* Standalone /sbin/getty invocation if exec'd directly */
    if (strcmp(base, "getty") == 0) {
        return run_getty_child(argc, argv, "gt");
    }

    /* PID 1 supervisor: use O_NOCTTY so getty cleanly acquires /dev/tty1 */
    {
        int fd = open("/dev/tty1", O_RDWR | O_NOCTTY, 0);
        if (fd >= 0) {
            if (fd != 0) { dup2(fd, 0); close(fd); }
            dup2(0, 1);
            dup2(0, 2);
        }
    }

    remount_root_rw_and_setup();

    /* Sync kernel wall-clock time from /dev/rtc (DS3231M) */
    {
        pid_t spid = fork();
        if (spid == 0) {
            char *sargv[2] = { "setdate", NULL };
            char *senvp[2] = { "PATH=/bin:/usr/bin", NULL };
            execve("/bin/setdate", sargv, senvp);
            _exit(0);
        }
        if (spid > 0) {
            int st = 0;
            while (waitpid(spid, &st, 0) < 0 && errno == EINTR)
                ;
        }
    }

    out_str("\r\nAIM-65 NEO FUZIX userland init\r\n");
    /* Advertise optional NEO-MUX v1 capability via invisible ECMA-48 APC sequence */
    out_str("\x1b_NEO-MUX 1\x1b\\");

    /* Release /dev/tty1 so getty becomes session leader and controlling tty owner */
    close(0);
    close(1);
    close(2);

    signal(SIGHUP, on_hup);
    signal(SIGUSR1, on_usr1);

    load_inittab();

    /* Phase A: sysinit & bootwait */
    for (int i = 0; i < tab_count; i++) {
        if (tab[i].action == ACT_SYSINIT || tab[i].action == ACT_BOOTWAIT)
            spawn_entry(&tab[i], true);
    }

    /* Phase B: once entries */
    for (int i = 0; i < tab_count; i++) {
        if (tab[i].action == ACT_ONCE && !tab[i].ran_once)
            spawn_entry(&tab[i], false);
    }

    for (;;) {
        int st = 0;
        int carrier_mask = -1;
        pid_t dead;

        got_usr1 = 0;
        for (int i = 0; i < tab_count; i++) {
            if (tab[i].pid > 0)
                continue;
            if (tab[i].action == ACT_RESPAWN) {
                spawn_entry(&tab[i], false);
            } else if (tab[i].action == ACT_ONDEMAND && tab[i].tty_minor >= 1U) {
                if (carrier_mask < 0)
                    carrier_mask = query_tty_carrier();
                if (carrier_mask & (1 << tab[i].tty_minor))
                    spawn_entry(&tab[i], false);
            }
        }

        if (got_usr1)
            continue;
        dead = waitpid(-1, &st, 0);
        if (dead > 0) {
            for (int i = 0; i < tab_count; i++) {
                if (tab[i].pid == dead) {
                    tab[i].pid = 0;
                    utmp_record(DEAD_PROCESS, dead, NULL, tab[i].id, "", "");
                }
            }
        }

        if (got_hup) {
            got_hup = 0;
            load_inittab();
        }
    }
    return 0;
}
