CC ?= cc
CFLAGS ?= -O2 -Wall -Wextra

bf: bf.c
	$(CC) $(CFLAGS) -o bf bf.c

test: bf
	./test.sh

clean:
	rm -f bf

.PHONY: test clean
