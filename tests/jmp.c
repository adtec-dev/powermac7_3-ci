/*
 * setjmp(3) and sigsetjmp(3): the jump comes back with its value, the
 * registers and the signal mask are those of the call.
 */
#include <setjmp.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>

static int bad;

static void
check(const char *what, int ok)
{
	printf("%-4s %s\n", ok ? "ok" : "FAIL", what);
	if (!ok)
		bad = 1;
}

static void
setmask(int sig)
{
	sigset_t set;

	sigemptyset(&set);
	sigaddset(&set, SIGUSR1);
	if (sig != 0)
		sigaddset(&set, sig);
	sigprocmask(SIG_SETMASK, &set, NULL);
}

/* 1 if the mask is SIGUSR1 alone */
static int
mask_is_kept(void)
{
	sigset_t set;
	int i;

	sigprocmask(SIG_BLOCK, NULL, &set);
	for (i = 1; i < NSIG; i++)
		if (sigismember(&set, i) != (i == SIGUSR1))
			return 0;
	return 1;
}

/* Enough live values to fill the registers that a call preserves */
#define	TEST(name, set, jump, mask)					\
static void								\
name(long n)								\
{									\
	jmp_buf_t env;							\
	long a = n + 1, b = n * 3, c = n ^ 5, d = n << 2, e = n - 7;	\
	long f = n * 11, g = n + 13, h = n * 17, i = n - 19, j = n * 23;\
	int r;								\
									\
	setmask(0);							\
	r = set;							\
	if (r == 0) {							\
		setmask(SIGILL);					\
		jump;							\
	}								\
	check(#name " value", r == 42);					\
	check(#name " registers", a == n + 1 && b == n * 3 &&		\
	    c == (n ^ 5) && d == n << 2 && e == n - 7 && f == n * 11 &&	\
	    g == n + 13 && h == n * 17 && i == n - 19 && j == n * 23);	\
	check(#name " mask", mask_is_kept() == (mask));			\
}

typedef sigjmp_buf jmp_buf_t;

/*
 * Jump with something else in the other argument registers: right after
 * setjmp() they may still hold the address of the buffer.  __noipa__
 * keeps the compiler from dropping the arguments.
 */
static void __attribute__((__noipa__))
leap(jmp_buf env, int val, long a, long b, long c, long d)
{

	__asm volatile("" : : "r"(a), "r"(b), "r"(c), "r"(d));
	longjmp(env, val);
}

TEST(sig_1, sigsetjmp(env, 1), siglongjmp(env, 42), 1)
TEST(sig_0, sigsetjmp(env, 0), siglongjmp(env, 42), 0)
TEST(plain, setjmp(env), leap(env, 42, 8, 8, 8, 8), 1)
TEST(under, _setjmp(env), _longjmp(env, 42), 0)

int
main(int argc, char **argv)
{

	printf("JMP-BEGIN\n");
	sig_1(argc * 1000003L);
	sig_0(argc * 1000003L);
	under(argc * 1000003L);
	/* a crash in the last one leaves the others on the screen */
	fflush(stdout);
	plain(argc * 1000003L);
	printf("JMP-END %s\n", bad ? "bad" : "good");
	return bad;
}
