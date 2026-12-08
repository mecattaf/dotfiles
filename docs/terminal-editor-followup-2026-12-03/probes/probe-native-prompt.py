import json, os, pathlib, re, statistics, subprocess, time

base = pathlib.Path('/tmp/dotfiles-tool-simplification-20261203')
source = base / 'home/dot_config/fish/functions/fish_prompt.fish'
right = base / 'home/dot_config/fish/functions/fish_right_prompt.fish'
ansi = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
env = dict(os.environ, TERM='xterm-kitty', COLORTERM='truecolor')
fish_binary = env.get('PROMPT_AUDIT_FISH', 'fish')
cases = {
    'success': 'true', 'failure': 'false', 'exit127': 'audit_return 127',
    'interrupt': 'audit_return 130', 'sigpipe': 'audit_return 141',
    'pipeline_middle': 'audit_return 0 | audit_return 2 | audit_return 0',
    'pipeline_last': 'audit_return 0 | audit_return 2', 'negated': 'not false',
}
prefix = 'source $argv[1]; source $argv[2]; function audit_return; return $argv[1]; end; '
results = {}
for context in ('local', 'ssh_marked'):
    if context == 'ssh_marked':
        env['SSH_CONNECTION'] = '100.80.1.2 45678 100.80.1.3 22'
    else:
        for key in ('SSH_CONNECTION', 'SSH_CLIENT', 'SSH_TTY'):
            env.pop(key, None)
    results[context] = {}
    for name, command in cases.items():
        code = prefix + 'cd ~; ' + command + '; fish_prompt; fish_right_prompt'
        p = subprocess.run([fish_binary, '--no-config', '-c', code, str(source), str(right)],
                           capture_output=True, env=env, check=True)
        text = ansi.sub('', p.stdout.decode())
        assert not p.stderr, (name, p.stderr)
        assert text.startswith('\n~ \n'), (name, repr(text))
        assert text.endswith('❯ '), (name, repr(text))
        assert '\x1b[' in p.stdout.decode(), name
        # Native fish suppresses SIGPIPE and pipelines whose final status is 0.
        if name in ('success', 'negated', 'sigpipe', 'pipeline_middle'):
            assert text == '\n~ \n❯ ', (name, repr(text))
        else:
            assert '[' in text, (name, repr(text))
        results[context][name] = text
assert results['local'] == results['ssh_marked']
directory = pathlib.Path('/tmp/native-prompt-space é/long-subdirectory')
directory.mkdir(parents=True, exist_ok=True)
p = subprocess.run([fish_binary, '--no-config', '-c', prefix + 'cd $argv[3]; true; fish_prompt',
                    str(source), str(right), str(directory)], capture_output=True, env=env, check=True)
results['full_directory'] = ansi.sub('', p.stdout.decode())
assert str(directory) in results['full_directory']
samples = []
for trial in range(7):
    start = time.perf_counter_ns()
    subprocess.run([fish_binary, '--no-config', '-c', prefix +
                    'cd ~; for i in (seq 200); true; fish_prompt; fish_right_prompt; end',
                    str(source), str(right)], env=env, stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE, check=True)
    if trial:
        samples.append((time.perf_counter_ns() - start) / 1e6 / 200)
results['fish_binary'] = fish_binary
results['latency'] = {'median_amortized_ms': statistics.median(samples), 'samples_ms': samples,
                      'scope': 'resident native prompt+right prompt; shell startup amortized over 200 prompts'}
print(json.dumps(results, ensure_ascii=False, indent=2))
