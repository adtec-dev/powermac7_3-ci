/*
 * Just enough of atf-c.h to run the setjmp tests of NetBSD: the userland
 * here is built without ATF.  Each test runs in a child of its own.
 */
#ifndef ATF_C_H
#define	ATF_C_H

#include <sys/types.h>
#include <sys/wait.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

enum { T_PASS = 0, T_FAIL = 10, T_SKIP, T_XFAIL };

typedef struct atf_tc { int unused; } atf_tc_t;
typedef struct atf_tp { int bad; } atf_tp_t;
typedef int atf_error_t;

static int atf_xfail;

static __inline void __printflike(3, 0) __dead
atf_end(int code, const char *what, const char *fmt, va_list ap)
{
	printf("  %s: ", what);
	vprintf(fmt, ap);
	printf("\n");
	fflush(stdout);
	_exit(code);
}

static __inline void __printflike(1, 2) __dead __unused
atf_tc_fail(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	atf_end(atf_xfail ? T_XFAIL : T_FAIL, "fail", fmt, ap);
}

static __inline void __printflike(1, 2) __dead __unused
atf_tc_skip(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	atf_end(T_SKIP, "skip", fmt, ap);
}

static __inline void __dead __unused
atf_tc_pass(void)
{
	/* what was expected to fail did not */
	_exit(atf_xfail ? T_FAIL : T_PASS);
}

#define	atf_tc_expect_fail(...)	(atf_xfail = 1)
#define	atf_tc_set_md_var(tc, ...)	((void)(tc))
#define	atf_no_error()		0

#define	ATF_REQUIRE_MSG(x, ...)	do {					\
	if (!(x))							\
		atf_tc_fail(__VA_ARGS__);				\
} while (0)
#define	ATF_CHECK_MSG(x, ...)	ATF_REQUIRE_MSG(x, __VA_ARGS__)
#define	ATF_REQUIRE(x)		ATF_REQUIRE_MSG(x, "%s", #x)

#define	ATF_TC(n)		struct atf_tc atf_##n##_tc
#define	ATF_TC_HEAD(n, tc)						\
static void __unused atf_##n##_head(atf_tc_t *tc)
#define	ATF_TC_BODY(n, tc)						\
static void atf_##n##_body(const atf_tc_t *tc __unused)

static __inline void
atf_run(atf_tp_t *tp, const char *name, void (*body)(const atf_tc_t *))
{
	int st;
	pid_t pid;

	fflush(stdout);
	if ((pid = fork()) == 0) {
		(*body)(NULL);
		atf_tc_pass();
	}
	if (pid == -1 || waitpid(pid, &st, 0) == -1) {
		perror(name);
		exit(1);
	}
	if (WIFSIGNALED(st))
		printf("ATF FAIL %s: signal %d\n", name, WTERMSIG(st));
	else
		printf("ATF %s %s\n", WEXITSTATUS(st) == T_PASS ? "ok" :
		    WEXITSTATUS(st) == T_SKIP ? "skip" :
		    WEXITSTATUS(st) == T_XFAIL ? "expected-fail" : "FAIL",
		    name);
	if (WIFSIGNALED(st) || WEXITSTATUS(st) == T_FAIL)
		tp->bad = 1;
}

#define	ATF_TP_ADD_TC(tp, n)	atf_run(tp, #n, atf_##n##_body)
#define	ATF_TP_ADD_TCS(tp)						\
static atf_error_t atf_all(atf_tp_t *);					\
int									\
main(void)								\
{									\
	atf_tp_t t = { 0 };						\
									\
	(void)atf_all(&t);						\
	printf("ATF end %s\n", t.bad ? "bad" : "good");			\
	return t.bad;							\
}									\
static atf_error_t atf_all(atf_tp_t *tp)

#endif
