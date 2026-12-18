#!/usr/bin/perl
use strict;
use warnings;
use FindBin;
exec "$FindBin::Bin/texbundler.py", '--strip' or die "$!";
