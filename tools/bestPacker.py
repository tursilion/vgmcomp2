#!/usr/bin/env python3
"""bestPacker - runs, runs, and re-runs vgmcomp2 to try and find ideal packs of multiple songs.

While it's not a comprehensive search, it will come up with reasonably adequate
mappings of songs to individual packs based on best compression size within a
maximum you specify. It runs vgmcomp2.py (next to this script), and the files
must be local to work."""

import os
import subprocess
import sys

from vgmlib import out, atoi

EXECUTE_FAILED = 0xfffe
testOutput = "dummyxyzx.xxx"
VGMCOMP2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vgmcomp2.py')


class Runner:
    def __init__(self, verbose):
        self.verbose = verbose
        self.szBuf = ''

    def execute(self, args):
        """Runs vgmcomp2 with args, collecting its output in szBuf. Returns the
        exit code, or EXECUTE_FAILED."""
        if self.verbose:
            out(">> Execute %s\n" % ' '.join(['vgmcomp2'] + args))
        try:
            p = subprocess.run([sys.executable, VGMCOMP2] + args, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except OSError as e:
            out("Failed to create process using path %s, return code %d\n" % (' '.join(['vgmcomp2'] + args), e.errno or 0))
            self.szBuf = ''
            return EXECUTE_FAILED
        self.szBuf = p.stdout.decode('latin-1').replace('\r\n', '\n')
        return p.returncode

    def size(self):
        """the compressed size reported, or None"""
        p = self.szBuf.find("compressed to ")
        if p < 0:
            return None
        return atoi(self.szBuf[p + 14:])


def main(argv):
    out("VGMComp2 'Best' Packing Tool - v20210704 (Python)\n\n")
    argc = len(argv)
    if argc < 3:
        out("bestPacker [-maxsize <n>] [-args \"<args for vgmcomp2>\"] filename1 filename2 [...]\n")
        out("Tries all your songs and outputs a set of lists resulting in best packing\n")
        out("(This is a good one for -deepdive, if you are going to walk away from it)\n")
        out("-maxsize - pass in the maximum size in bytes, used to make it fit in bank switching (default 65536)\n")
        out("-args - make sure the arguments for vgmcomp2 are in quotation marks! You usually need at least -sn\n")
        out("-q - quiet verbose output\n")
        out("Warning: test output file '%s' will be overwritten if it exists.\n" % testOutput)
        return 1

    verbose = True
    maxSize = 65536
    outArgs = ""
    arg = 1
    while arg < argc and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-q':
            verbose = False
        elif a == '-maxsize':
            arg += 1
            if arg >= argc - 2:
                out("Not enough arguments for maxsize!\n")
                return 1
            maxSize = atoi(argv[arg])
        elif a == '-args':
            arg += 1
            if arg >= argc - 2:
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

    # the list is used as a stack, so it's stored backwards
    filenames = []
    for idx in range(argc - 1, arg - 1, -1):
        try:
            open(argv[idx], 'r').close()
        except OSError:
            out("** FAILED TO OPEN FILE %s\n" % argv[idx])
            return 1
        filenames.append(argv[idx])

    out("Going to work with %d filenames, maximum output size of %d bytes\n" % (len(filenames), maxSize))

    run = Runner(verbose)
    baseArgs = outArgs.split()
    cmdlines = []       # list of file lists
    cmdcounts = []
    failedfiles = []

    def counttrue(x):
        return sum(1 for q in x if q)

    def cmdstr(files):
        return "vgmcomp2 " + outArgs + ' ' + ' '.join(files)

    def start_list(first):
        """Start a new command line with one file. Returns True if it fits,
        False if it failed maxsize, or None to abort."""
        cmdlines.append([first])
        cmdcounts.append(0)
        if verbose:
            out("Testing %s (with %d files left)...\n" % (first, counttrue(filenames)))
        # make sure the basic commandline works
        if run.execute(baseArgs + [first, testOutput]) == EXECUTE_FAILED:
            out("******\n%s %s\n%s\n***** EXECUTE FAILED ON FIRST FILE - ABORTING.\n" % (cmdstr([first]), testOutput, run.szBuf))
            return None
        size = run.size()
        if size is None:
            out("******\n%s\n***** Can't find compression result ON FIRST FILE - ABORTING.\n" % run.szBuf)
            return None
        if size > maxSize:
            out("***** Can't match maxSize of %d bytes on just %s (got %d bytes), failing this file.\n" % (maxSize, first, size))
            failedfiles.append(first)
            return False
        cmdcounts[-1] = size    # just in case nothing beats the single file
        return True

    # build the basic command line - including the first file
    while True:
        r = start_list(filenames.pop())
        if r is None:
            return 1
        if r or not filenames:
            break

    while filenames:
        # see how many files we can add to it
        bestSize = maxSize
        bestIdx = -1
        bestFile = ''
        for currentTestFile in range(len(filenames) - 1, -1, -1):
            thisFile = filenames[currentTestFile]
            if not thisFile:
                continue
            if run.execute(baseArgs + cmdlines[-1] + [thisFile, testOutput]) == EXECUTE_FAILED:
                out("******\n%s %s %s\n%s\n***** EXECUTE FAILED ON %s FILE - ABORTING.\n" %
                    (cmdstr(cmdlines[-1]), thisFile, testOutput, run.szBuf, thisFile))
                return 1
            # if we didn't get an output size, it may have failed for too many notes or such, so no worries
            tst = run.size()
            if tst is not None and tst <= bestSize:
                # remember this is the file we want
                bestFile = thisFile
                bestIdx = currentTestFile
                bestSize = tst
                if verbose:
                    out("File %s reduced bestSize to %d\n" % (thisFile, bestSize))

        if bestIdx == -1:
            # this command is complete - start up a new one
            if verbose:
                out("Finished command string '%s' with best size %d bytes\n" % (cmdstr(cmdlines[-1]), cmdcounts[-1]))
            while True:
                thisFile = ''
                while not thisFile:
                    if not filenames:
                        break
                    thisFile = filenames.pop()
                if not thisFile:
                    break
                r = start_list(thisFile)
                if r is None:
                    return 1
                if r:
                    break
        else:
            # we can just append this filename and keep searching
            cmdlines[-1].append(bestFile)
            filenames[bestIdx] = ''
            out("Placed %s...\n" % bestFile)
            cmdcounts[-1] = bestSize

    out("* Search finished. %d commandlines found.\n" % len(cmdlines))
    for idx in range(len(cmdlines)):
        out("@rem Output size: %d bytes\n" % cmdcounts[idx])
        out("%s OutFile%02d.sbf\n" % (cmdstr(cmdlines[idx]), idx))
    if failedfiles:
        out("** WARNING **\nFailed files:\n")
        for f in failedfiles:
            out(" - %s\n" % f)
    out("\n**DONE**\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
