# Troubleshooting

## Common Issues

### ImportError: No module named 'analysis.adaptive'

**Cause:** Missing analysis modules or incorrect Python path.

**Fix:**
```bash
cd /path/to/reflex
pip install -e .
```

### ImportError: No module named 'analysis.health'

**Cause:** Same as above - missing health monitor module.

**Fix:** Same as above.

### Bridge fails to start with "Address already in use"

**Cause:** Stale socket file from previous run.

**Fix:**
```bash
rm /tmp/openclaw-reflex.sock  # or your configured socket path
python -m core.bridge
```

### Bridge fails to start with permission denied

**Cause:** Socket path in directory without write permissions.

**Fix:** Use /tmp/ or your home directory:
```bash
python -m core.bridge --socket-path ~/reflex.sock
```

### Tests fail with import errors

**Cause:** Tests import from `analysis.autonomy.core` but package structure changed.

**Fix:** Install package in editable mode:
```bash
cd reflex
pip install -e .
python -m pytest tests/ -v
```

## Getting Help

- Check [GitHub Issues](https://github.com/Milk825/reflex/issues)
- Review [Architecture Guide](./ARCHITECTURE.md)
