/* Boot the T1 (iBridge1,1) from its own iBoot the way Apple's EFI iOSBoot driver does:
 *   upload AP ticket -> "ticket" -> upload combined.memboot -> boot-args rd=md0 -> "memboot" (bRequest 1)
 * usage: t1-memboot <apticket.der> <combined.memboot>
 * Nothing is written to the T1's storage. */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <libirecovery.h>

static int on_recv(irecv_client_t c, const irecv_event_t *ev) {
	if (ev->size > 0) { fwrite(ev->data, 1, ev->size, stdout); fflush(stdout); }
	return 0;
}
static void drain(irecv_client_t c) { for (int i = 0; i < 3; i++) { irecv_receive(c); usleep(150000); } }

static int step(irecv_error_t e, const char *what) {
	printf("%-36s %s\n", what, e == IRECV_E_SUCCESS ? "ok" : irecv_strerror(e));
	fflush(stdout);
	return e == IRECV_E_SUCCESS;
}

int main(int argc, char **argv) {
	if (argc != 3) { fprintf(stderr, "usage: %s apticket.der combined.memboot\n", argv[0]); return 2; }
	irecv_client_t c = NULL;
	if (!step(irecv_open_with_ecid_and_attempts(&c, 0, 5), "connect to T1 (recovery)")) return 1;
	const struct irecv_device_info *di = irecv_get_device_info(c);
	if (!di || di->cpid != 0x8002 || di->bdid != 0x12) { fprintf(stderr, "not an x619ap T1, refusing\n"); return 1; }
	int mode = 0; irecv_get_mode(c, &mode);
	if (mode != IRECV_K_RECOVERY_MODE_1 && mode != IRECV_K_RECOVERY_MODE_2 && mode != IRECV_K_RECOVERY_MODE_3 && mode != IRECV_K_RECOVERY_MODE_4) {
		fprintf(stderr, "T1 is not in recovery mode (mode 0x%x), refusing\n", mode); return 1;
	}
	irecv_event_subscribe(c, IRECV_RECEIVED, on_recv, NULL);
	printf("device nonce: "); for (int i = 0; i < di->ap_nonce_size; i++) printf("%02x", di->ap_nonce[i]); printf("\n");
	drain(c);
	if (!step(irecv_send_file(c, argv[1], IRECV_SEND_OPT_NONE), "upload AP ticket")) return 1;
	if (!step(irecv_send_command(c, "ticket"), "command: ticket")) return 1;
	drain(c);
	if (!step(irecv_send_file(c, argv[2], IRECV_SEND_OPT_NONE), "upload combined.memboot")) return 1;
	drain(c);
	if (!step(irecv_send_command(c, "setenv boot-args rd=md0"), "command: setenv boot-args rd=md0")) return 1;
	drain(c);
	irecv_error_t e = irecv_send_command_breq(c, "memboot", 1);
	/* a successful memboot may reset the USB connection before the reply arrives */
	printf("%-36s %s\n", "command: memboot (bRequest 1)", e == IRECV_E_SUCCESS ? "ok" : irecv_strerror(e));
	drain(c);
	irecv_close(c);
	return 0;
}
