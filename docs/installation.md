# Installation Guide

## Prerequisites

- Python 3.10+
- Node.js 18+ and npm (for OpenClaw plugin)
- Unix-like environment (Linux/macOS) with Unix Domain Socket support

## Install Python Package

```bash
# Clone the repository
git clone https://github.com/Milk825/reflex.git
cd reflex

# Install Python package
pip install -e .

# Or install without editable mode
pip install .
```

## Test Installation

```bash
# Test imports
python -c "from analysis.adaptive.engine import AdaptiveBehaviorEngine; print('✓ OK')"
python -c "from analysis.health.monitor import HealthMonitor; print('✓ OK')"
python -c "from analysis.interventions.engine import InterventionEngine; print('✓ OK')"
python -c "from core.integration import AutonomyCoordinator; print('✓ OK')"

# Test bridge
python -m core.bridge --help
```

## Run Standalone

```bash
# Start the bridge
python -m core.bridge --socket-path /tmp/reflex.sock
```

## OpenClaw Plugin (Optional)

If using with OpenClaw:

```bash
cd plugin-typescript
npm install
npm run build
openclaw plugins install .
```

## Troubleshooting

### Import Errors

If you get `ModuleNotFoundError`:
```bash
# Make sure you're in the repo directory
cd /path/to/reflex

# Reinstall
pip install -e . --force-reinstall
```

### Bridge Won't Start

Check if socket path is valid:
```bash
ls -la /tmp/reflex.sock
```

If it exists and is stale:
```bash
rm /tmp/reflex.sock
python -m core.bridge
```
