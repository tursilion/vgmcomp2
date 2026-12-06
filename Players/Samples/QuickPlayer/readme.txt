Chaining allows a player to branch out to a cartridge program when the song ends.

Your program needs to load the target program, and change the flags variable for chaining.

// 00: six bytes of flag (~~FLAG)
// 06: two bytes for SN music (can be 0)
// 08: two bytes for SID or AY music (can be 0)
// 0A: three bytes of SID flags
// 0D: one byte of loop
// 0E: two bytes of pointer to a memory address for chaining

The address provided in the flags variable is the address of a cartridge page. The TI and Coleco versions each operate differently.

The TI version will bank the cartridge page in, and then start the first program in the program list.

  mov r0,@>6000     * page select (patched when copied to RAM)
  mov @>6006,r0     * pointer to program list
  inct r0           * point to start address of first program
  mov *r0,r0        * get start address
  b *r0             * execute it

The Coleco version will bank the cartridge page in using the Megacart scheme, and jump to 0xC000

  LD   a,($ffff)    ; page select (patched when copied to RAM)
  JP   $c000        ; execute it

  The code above is copied to RAM and executed from there, which permits the cartridge page to change without crashing the program.

  When you build your cartridge, you can hard code the chain entry as you build the ROM image. If you are using the TI, you can
  also load the file into RAM first and then patch it there (this is not an option for the Coleco).

====

Program merging allows separate loading of music and program:

Load addresses
  - TI: the player is an EA5 program loaded at >2100. The music goes at >A000 (up to about 24K) as extra EA5 files. The
    first song is at >A000 and the second follows it, word-aligned. The tool sets the player's EA5 header flag to >FFFF
    so the loader keeps loading the music files.
  - Coleco: the player is a 32K ROM at >8000, and the music is placed at >A000 inside that ROM.

  Text block: a 768-byte full screen, found by searching for the ~~~~DATAHERE~~~~ marker. The ASCII number after the
  marker is the row limit for that player. Lines are centered, 32 characters each.

  Flags block: found by searching for ~~FLAG.

  +----------------------------------------------------------------------+
  ¦ Offset ¦                          Contents                           ¦
  +--------+-------------------------------------------------------------¦
  ¦ 00     ¦ ~~FLAG                                                      ¦
  +--------+-------------------------------------------------------------¦
  ¦ 06     ¦ Address of the SN song (0 if none)                          ¦
  +--------+-------------------------------------------------------------¦
  ¦ 08     ¦ Address of the SID song (TI) or AY song (Coleco), 0 if none ¦
  +--------+-------------------------------------------------------------¦
  ¦ 0A     ¦ 3 SID control bytes (TI only)                               ¦
  +--------+-------------------------------------------------------------¦
  ¦ 0D     ¦ Loop flag                                                   ¦
  +--------+-------------------------------------------------------------¦
  ¦ 0E     ¦ Chain pointer (cartridge page)                              ¦
  +----------------------------------------------------------------------+

  Addresses are stored in each machine's own byte order.

  Pointers in the startup code, so external tools can find the text without searching:
  - TI: the word at file offset >32 (after the headers) first holds the address of SongLoop. The tool overwrites it with
    the text block's offset. The row count goes into the unused second byte of the LIMI 0 instruction.
  - Coleco: the same arrangement, with the pointer at 0x28 and the row count at 0x24 (the first byte of the " / / NOT"
    version string).

  Possible bug

  At QuickPlayerDlg.cpp:520, text_offset = p-program-128-6 removes the TI file headers for both platforms. The Coleco
  ROM has no headers, so the text offset written into a Coleco ROM is probably 134 bytes too low. The players don't read
  that slot themselves, so it would only affect an external tool or loader that uses it to find the text.
  