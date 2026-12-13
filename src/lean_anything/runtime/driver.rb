# Runs the original Ruby for lean-anything. Standard library only; Ruby 2.6 or newer.
#
#     ruby driver.rb --root ROOT --module FILE --unit UNIT_DIR
#
# It speaks the protocol of driver.py: one JSON request per line on standard input, one answer per
# line on standard output, values tagged as in wire.py. A function is a top-level method (`escape`)
# or a method of a module or class (`Shellwords.escape`). Ruby has no tuples, so the unit's declared
# types (unit.json) say when an Array travels as a tuple. A String travels as str, except a binary
# (ASCII-8BIT) one, which travels as bytes.

require 'digest'
require 'json'
require 'stringio'

OPTS = Hash[ARGV.each_slice(2).map { |k, v| [k.sub(/\A--/, ''), v] }]
ROOT = File.expand_path(OPTS['root'])
MODULE_FILE = File.expand_path(OPTS['module'], ROOT)

# Answers go to the real standard output; anything else written there goes to stderr, or into the
# answer's "stdout" while a call runs.
PROTO = STDOUT.dup
PROTO.sync = true
STDOUT.reopen(STDERR)

class Unencodable < StandardError; end
CANONICAL_NAN = '7ff8000000000000'.freeze

def encode(v, t = nil)
  if t && t['t'] == 'optional'
    return v.nil? ? { 'none' => nil } : encode(v, t['of'])
  end
  case v
  when true, false then { 'bool' => v }
  when nil then { 'none' => nil }
  when Integer then { 'int' => v.to_s }
  when Float then { 'float' => v.nan? ? CANONICAL_NAN : [v].pack('G').unpack1('H*') }
  when String
    return { 'bytes' => v.b.unpack1('H*') } if t ? t['t'] == 'bytes' : v.encoding == Encoding::ASCII_8BIT
    s = v.encoding == Encoding::UTF_8 || v.encoding == Encoding::ASCII_8BIT ? v.dup.force_encoding(Encoding::UTF_8) : v.encode(Encoding::UTF_8)
    raise Unencodable, 'a String that is not valid UTF-8' unless s.valid_encoding?
    { 'str' => s }
  when Array
    if t && t['t'] == 'tuple'
      { 'tuple' => v.each_with_index.map { |x, i| encode(x, t['of'][i]) } }
    else
      { 'list' => v.map { |x| encode(x, t && t['of']) } }
    end
  when Hash then { 'dict' => v.map { |k, x| [encode(k, t && t['key']), encode(x, t && t['value'])] } }
  else raise Unencodable, "a value of class #{v.class}"
  end
rescue EncodingError => e
  raise Unencodable, "a String that cannot be read as UTF-8 (#{e.message})"
end

def decode(d, t = nil)
  tag, x = d.first
  if t && t['t'] == 'optional'
    return tag == 'none' ? nil : decode(d, t['of'])
  end
  case tag
  when 'int' then Integer(x, 10)
  when 'float' then [x].pack('H*').unpack1('G')
  when 'bool' then x
  when 'str' then x.dup
  when 'bytes' then [x].pack('H*')
  when 'none' then nil
  when 'list' then x.map { |e| decode(e, t && t['of']) }
  when 'tuple' then x.each_with_index.map { |e, i| decode(e, t && t['of'] && t['of'][i]) }
  when 'dict'
    x.each_with_object({}) { |(k, e), h| h[decode(k, t && t['key'])] = decode(e, t && t['value']) }
  else raise ArgumentError, "not a tagged value: #{d.inspect}"
  end
end

TYPES = {}
if OPTS['unit']
  begin
    unit = JSON.parse(File.read(File.join(OPTS['unit'], 'unit.json')))
    (unit['functions'] || []).each do |f|
      TYPES[f['python']] = { 'params' => f['params'].map { |p| p['type'] }, 'returns' => f['returns'] }
    end
  rescue StandardError
    nil
  end
end

def lookup(name)
  i = name.rindex('.')
  owner = i ? Object.const_get(name[0...i]) : TOPLEVEL_BINDING.receiver
  owner.method(i ? name[(i + 1)..-1] : name)
rescue NameError
  raise NameError, "#{OPTS['module']} has no method #{name}"
end

def fingerprints
  files = ($LOADED_FEATURES + [MODULE_FILE]).map { |f| File.expand_path(f) }.uniq.sort
  out = {}
  files.each do |f|
    next unless f.start_with?(ROOT + '/') && File.file?(f)
    rel = f[(ROOT.length + 1)..-1]
    next if rel.split('/').any? { |p| %w[vendor lean-anything .bundle].include?(p) }
    out[rel] = Digest::SHA256.file(f).hexdigest
  end
  out
end

def text(s)
  s.to_s.encode(Encoding::UTF_8, invalid: :replace, undef: :replace)
end

def signature(name)
  m = lookup(name)
  params = []
  m.parameters.each_with_index do |(kind, pname), i|
    pname = (pname || "arg#{i}").to_s
    case kind
    when :req, :opt then params << { 'name' => pname, 'kind' => 'POSITIONAL_OR_KEYWORD', 'type' => { 't' => 'missing' } }
    when :rest then params << { 'name' => pname, 'kind' => 'VAR_POSITIONAL', 'type' => { 't' => 'missing' } }
    when :keyrest then params << { 'name' => pname, 'kind' => 'VAR_KEYWORD', 'type' => { 't' => 'missing' } }
    when :key, :keyreq
      params << { 'name' => pname, 'kind' => 'POSITIONAL_OR_KEYWORD', 'type' => { 't' => 'unsupported', 'why' => 'a keyword argument' } }
    end
  end
  file, line = m.source_location
  out = { 'params' => params, 'returns' => { 't' => 'missing' } }
  out['file'] = File.expand_path(file) if file
  out['line'] = line if line
  out
end

def call(req)
  m = lookup(req['fn'])
  spec = TYPES[req['fn']] || { 'params' => [] }
  types = spec['params']
  begin
    args = req['args'].each_with_index.map { |a, i| decode(a, types[i]) }
    before = args.each_with_index.map { |a, i| encode(a, types[i]) }
  rescue Unencodable => e
    return { 'unencodable' => e.message }
  end
  buf = StringIO.new
  saved = $stdout
  $stdout = buf
  begin
    result = m.call(*args)
    $stdout = saved
    answer = { 'ok' => encode(result, spec['returns']) }
  rescue Unencodable => e
    answer = { 'unencodable' => e.message }
  rescue Exception => e # rubocop:disable Lint/RescueException: SystemExit and the rest are outcomes too
    answer = { 'raise' => { 'type' => text(e.class.name || e.class), 'message' => text(e.message) } }
  ensure
    $stdout = saved
  end
  after = begin
    args.each_with_index.map { |a, i| encode(a, types[i]) }
  rescue Unencodable
    nil
  end
  answer['mutated'] = true if after != before
  answer['stdout'] = text(buf.string) unless buf.string.empty?
  answer
end

def handle(req)
  case req['op']
  when 'hello'
    engine = RUBY_ENGINE == 'ruby' ? 'Ruby' : RUBY_ENGINE
    { 'runtime' => "#{engine} #{RUBY_VERSION}", 'module' => OPTS['module'], 'files' => fingerprints }
  when 'signature' then signature(req['fn'])
  when 'call' then call(req)
  else { 'protocol_error' => "unknown op #{req['op'].inspect}" }
  end
end

[ROOT, File.join(ROOT, 'lib')].each { |d| $LOAD_PATH.unshift(d) unless $LOAD_PATH.include?(d) }
begin
  saved = $stdout
  $stdout = StringIO.new
  require MODULE_FILE
rescue Exception => e # rubocop:disable Lint/RescueException
  $stdout = saved
  PROTO.write(JSON.generate('import_error' => "#{e.class}: #{text(e.message)}") + "\n")
  exit 3
ensure
  $stdout = saved
end
PROTO.write(JSON.generate('ready' => true) + "\n")

while (line = STDIN.gets)
  next if line.strip.empty?
  answer = begin
    handle(JSON.parse(line))
  rescue StandardError => e
    { 'protocol_error' => "#{e.class}: #{text(e.message)}" }
  end
  PROTO.write(JSON.generate(answer) + "\n")
end
