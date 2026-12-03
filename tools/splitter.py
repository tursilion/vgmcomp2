#!/usr/bin/env python3
"""splitter - chops up a prepared PSG file to try and fit a target size.
Repeatedly runs vgmcomp2 until it has sent the entire file. Early version, a
lot is hard coded... It runs vgmcomp2.py (next to this script)."""

import os
import sys

from vgmlib import out, atoi
from bestPacker import Runner, EXECUTE_FAILED

testOutput = "dummyxyzx.xxx"


def main(argv):
    out("VGMComp2 Splitting Tool - v20241010 (Python)\n\n")
    argc = len(argv)
    if argc < 3:
        out("splitter [-maxsize <n>] [-args \"<args for vgmcomp2>\"] filename\n")
        out("Splits up the snpsg file repeatedly for vgmcomp2 until the compressed file fits the size requested.\n")
        out("(This is a good one for -deepdive, if you are going to walk away from it)\n")
        out("-maxsize - pass in the maximum size in bytes, used to make it fit in bank switching (default 8100)\n")
        out("-slack - pass a slack value as a whole number percent (default is '5')\n")
        out("-args - make sure the arguments for vgmcomp2 are in quotation marks! You usually need at least -sn\n")
        out("-q - quiet verbose output\n")
        out("Warning: test output file '%s' will be overwritten if it exists.\n" % testOutput)
        return 1

    verbose = True
    maxSize = 8100      # 8k minus a bit for cartridge headers and fluff
    slack = 5           # 5 percent slack is close enough
    outArgs = ""
    arg = 1
    while arg < argc and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-q':
            verbose = False
        elif a == '-maxsize':
            arg += 1
            if arg >= argc - 1:
                out("Not enough arguments for maxsize!\n")
                return 1
            maxSize = atoi(argv[arg])
        elif a == '-slack':
            arg += 1
            if arg >= argc - 1:
                out("Not enough arguments for slack!\n")
                return 1
            slack = atoi(argv[arg])
            if slack < 1:
                out("Slack can not be less than 1! Using 1.\n")
                slack = 1
        elif a == '-args':
            arg += 1
            if arg >= argc - 1:
                out("Not enough arguments for args!\n")
                return 1
            outArgs = argv[arg]
        else:
            out("Unrecognized option '%s'\n" % a)
            return -1
        arg += 1
    if arg >= argc:
        out("Not enough arguments.\n")
        return -1

    name = argv[arg]
    try:
        with open(name, 'r', errors='replace') as fp:
            lines = fp.read().splitlines(keepends=True)
    except OSError:
        out("** FAILED TO OPEN FILE %s\n" % name)
        return 1

    currentTest = len(lines)
    stepSize = currentTest
    fileIndex = 1
    lineSlack = currentTest * slack // 100 + 1
    out("Input file has %d lines, target size %d bytes with slack of %d%% (%d bytes)\n" % (len(lines), maxSize, slack, lineSlack))

    run = Runner(verbose)
    baseArgs = outArgs.split()
    while True:
        # build the basic command line - including the output file
        fn = "%s_%02d.sbf" % (name, fileIndex)
        if currentTest < 2:
            out("** Warning: ended with %d lines remaining...\n" % currentTest)
            break
        if verbose:
            out("Testing %s_%02d (%d lines with %d lines left)...\n" % (testOutput, fileIndex, currentTest, len(lines)))

        # write out the test file
        try:
            with open(testOutput, 'w') as fp:
                fp.write(''.join(lines[:currentTest]))
        except OSError:
            out("*** Can't write temporary file %s, abort.\n" % testOutput)
            return 1
        workLines = lines[currentTest:]

        # run the commandline
        if run.execute(baseArgs + [testOutput, fn]) == EXECUTE_FAILED:
            out("******\nvgmcomp2 %s %s %s\n%s\n***** EXECUTE FAILED - ABORTING.\n" % (outArgs, testOutput, fn, run.szBuf))
            return 1
        # delete the temporary file
        try:
            os.remove(testOutput)
        except OSError:
            pass

        # okay, we succeeded, we think. Get the output size
        bestSize = run.size()
        if bestSize is None:
            out("******\n%s\n***** Can't find compression result - ABORTING.\n" % run.szBuf)
            return 1

        if bestSize > maxSize:
            if verbose:
                out("Got %d bytes, too large.\n" % bestSize)
            try:
                os.remove(fn)
            except OSError:
                pass
            if stepSize <= 2:
                # nothing we can do, we are done. Go back to the previous test
                currentTest -= stepSize
                if currentTest < 2:
                    out("***** Impossible test - out of lines. Check requirements.\n")
                    return 1
                stepSize = 0
                continue
            stepSize = (stepSize + 1) // 2      # round up
            currentTest -= stepSize
            if currentTest < 2:
                out("***** Impossible test - out of lines. Check requirements.\n")
                return 1
            continue
        if bestSize < maxSize - lineSlack:
            # make sure this wasn't all we had left anyway
            if currentTest < len(lines):
                if verbose:
                    out("Got %d bytes, too small.\n" % bestSize)
                try:
                    os.remove(fn)
                except OSError:
                    pass
                stepSize = (stepSize + 1) // 2
                if stepSize < 1:
                    out("Out of steps, this is as close as we can get. Adjust slack!\n")
                else:
                    currentTest += stepSize
                    if currentTest < 2:
                        out("***** Impossible test - out of lines. Check requirements.\n")
                        return 1
                    continue
        if verbose:
            out("File %d got size of %d\n" % (fileIndex, bestSize))
        fileIndex += 1
        lines = workLines
        currentTest = len(lines)
        stepSize = currentTest
        if not lines:
            break

    out("\n**DONE** %d files generated.\n" % (fileIndex - 1))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
