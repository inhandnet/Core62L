/* Build on Debian 13 arm64 with libcurl4-openssl-dev and libssl-dev.
 * gcc -Wall -O2 https-tee.c -o https-tee -lcurl -lcrypto
 * ./https-tee https://192.0.2.1:8443/ ca.crt client-01 client-01.pem
 * HTTPS only. Read the device certificate from OP-TEE into memory.
 * Use the private key reference created by tee-key for signing. */
#include <curl/curl.h>
#include <openssl/err.h>
#include <openssl/store.h>
#include <openssl/x509.h>
#include <stdio.h>
#include <string.h>

static X509 *load_cert(const char *name)
{
    char uri[128];
    const char *valid = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
    size_t len = strlen(name);
    if (len < 1 || len > 64 || !strchr(valid, name[0]))
        return NULL;
    for (size_t i = 1; i < len; ++i)
        if (!strchr(valid, name[i]) && !strchr("._-", name[i]))
            return NULL;
    snprintf(uri, sizeof(uri), "pkcs11:token=device;object=%s;type=cert", name);

    OSSL_STORE_CTX *store = OSSL_STORE_open(uri, NULL, NULL, NULL, NULL);
    if (!store)
        return NULL;
    X509 *cert = NULL;
    while (!OSSL_STORE_eof(store)) {
        OSSL_STORE_INFO *item = OSSL_STORE_load(store);
        if (!item)
            break;
        if (OSSL_STORE_INFO_get_type(item) == OSSL_STORE_INFO_CERT)
            cert = OSSL_STORE_INFO_get1_CERT(item);
        OSSL_STORE_INFO_free(item);
        if (cert)
            break;
    }
    OSSL_STORE_close(store);
    return cert;
}

static size_t discard(char *data, size_t size, size_t count, void *arg)
{
    (void)data;
    (void)arg;
    return size * count;
}

#define SET(option, value) do { \
    rc = curl_easy_setopt(c, option, value); \
    if (rc != CURLE_OK) goto done; \
} while (0)

int main(int argc, char **argv)
{
    if (argc != 5) {
        fprintf(stderr, "Usage: %s HTTPS_URL CA_FILE KEY_NAME KEY_REF\n", argv[0]);
        return 2;
    }
    X509 *cert = load_cert(argv[3]);
    unsigned char *der = NULL;
    int len = cert ? i2d_X509(cert, &der) : 0;
    X509_free(cert);
    if (len <= 0) {
        fprintf(stderr, "Cannot read OP-TEE certificate for '%s'\n", argv[3]);
        ERR_print_errors_fp(stderr);
        return 1;
    }

    struct curl_blob blob = {der, (size_t)len, CURL_BLOB_COPY};
    CURL *c = curl_easy_init();
    CURLcode rc = CURLE_FAILED_INIT;
    long status = 0;
    if (!c) goto done;
    SET(CURLOPT_URL, argv[1]);
    SET(CURLOPT_PROTOCOLS_STR, "https");
    SET(CURLOPT_TIMEOUT, 20L);
    SET(CURLOPT_CAINFO, argv[2]);
    SET(CURLOPT_SSL_VERIFYPEER, 1L);
    SET(CURLOPT_SSL_VERIFYHOST, 2L);
    SET(CURLOPT_SSLCERTTYPE, "DER");
    SET(CURLOPT_SSLCERT_BLOB, &blob);
    SET(CURLOPT_SSLKEY, argv[4]);
    SET(CURLOPT_WRITEFUNCTION, discard);
    rc = curl_easy_perform(c);
    if (rc == CURLE_OK)
        rc = curl_easy_getinfo(c, CURLINFO_RESPONSE_CODE, &status);
done:
    if (rc != CURLE_OK)
        fprintf(stderr, "%s\n", curl_easy_strerror(rc));
    else
        printf("OP-TEE certificate: %s\nHTTP %ld\n", argv[3], status);
    curl_easy_cleanup(c);
    OPENSSL_free(der);
    return rc == CURLE_OK && status == 200 ? 0 : 1;
}
