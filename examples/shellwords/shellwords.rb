# `Shellwords.shellescape` from ruby/shellwords v0.3.0 (lib/shellwords.rb), copied verbatim.
# Copyright (C) 1993-2013 Yukihiro Matsumoto. Licensed under the Ruby license or BSD-2-Clause:
# https://github.com/ruby/shellwords/blob/master/BSDL

module Shellwords
  def shellescape(str)
    str = str.to_s

    # An empty argument will be skipped, so return empty quotes.
    return "''".dup if str.empty?

    # Shellwords cannot contain NUL characters.
    raise ArgumentError, "NUL character" if str.index("\0")

    str = str.dup

    # Treat multibyte characters as is.  It is the caller's responsibility
    # to encode the string in the right encoding for the shell
    # environment.
    str.gsub!(/[^A-Za-z0-9_\-.,:+\/@\n]/, "\\\\\\&")

    # A LF cannot be escaped with a backslash because a backslash + LF
    # combo is regarded as a line continuation and simply ignored.
    str.gsub!(/\n/, "'\n'")

    return str
  end

  module_function :shellescape
end
