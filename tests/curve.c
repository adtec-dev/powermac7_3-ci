/*
 * curve name rounds msg peer.pem: make keys on a curve, sign msg and check
 * it.  Leave the last key in pub.pem, its signature in sig and the secret
 * shared with peer.pem in secret, for another machine to look at.
 */
#include <err.h>
#include <stdio.h>
#include <stdlib.h>

#include <openssl/ec.h>
#include <openssl/evp.h>
#include <openssl/pem.h>

static void
save(const char *name, const unsigned char *p, size_t len)
{
	FILE *fp;

	if ((fp = fopen(name, "wb")) == NULL ||
	    fwrite(p, 1, len, fp) != len || fclose(fp) != 0)
		err(1, "%s", name);
}

int
main(int argc, char **argv)
{
	unsigned char msg[1024], sig[256], secret[128];
	size_t msglen, siglen, secretlen;
	EVP_PKEY *key, *peer;
	EVP_PKEY_CTX *kctx;
	EVP_MD_CTX *ctx;
	FILE *fp;
	int bad, i, rounds;

	if (argc != 5)
		errx(1, "usage: curve name rounds msg peer.pem");
	rounds = atoi(argv[2]);
	if (rounds < 1)
		errx(1, "rounds: %s", argv[2]);
	if ((fp = fopen(argv[3], "rb")) == NULL)
		err(1, "%s", argv[3]);
	msglen = fread(msg, 1, sizeof(msg), fp);
	fclose(fp);
	if ((fp = fopen(argv[4], "rb")) == NULL)
		err(1, "%s", argv[4]);
	peer = PEM_read_PUBKEY(fp, NULL, NULL, NULL);
	fclose(fp);

	key = NULL;
	siglen = 0;
	for (bad = i = 0; i < rounds; i++) {
		EVP_PKEY_free(key);
		siglen = sizeof(sig);
		key = EVP_EC_gen(argv[1]);
		ctx = EVP_MD_CTX_new();
		if (key == NULL || ctx == NULL ||
		    EVP_DigestSignInit(ctx, NULL, EVP_sha256(), NULL,
		    key) != 1 ||
		    EVP_DigestSign(ctx, sig, &siglen, msg, msglen) != 1 ||
		    EVP_MD_CTX_reset(ctx) != 1 ||
		    EVP_DigestVerifyInit(ctx, NULL, EVP_sha256(), NULL,
		    key) != 1 ||
		    EVP_DigestVerify(ctx, sig, siglen, msg, msglen) != 1)
			bad++;
		EVP_MD_CTX_free(ctx);
	}
	printf("%s: %d rounds, %d bad, %s\n", argv[1], rounds, bad,
	    OpenSSL_version(OPENSSL_VERSION));
	if (bad != 0)
		return 1;

	secretlen = sizeof(secret);
	kctx = EVP_PKEY_CTX_new(key, NULL);
	if (peer == NULL || kctx == NULL || EVP_PKEY_derive_init(kctx) != 1 ||
	    EVP_PKEY_derive_set_peer(kctx, peer) != 1 ||
	    EVP_PKEY_derive(kctx, secret, &secretlen) != 1)
		errx(1, "no shared secret");
	save("sig", sig, siglen);
	save("secret", secret, secretlen);
	if ((fp = fopen("pub.pem", "w")) == NULL ||
	    PEM_write_PUBKEY(fp, key) != 1 || fclose(fp) != 0)
		err(1, "pub.pem");
	return 0;
}
