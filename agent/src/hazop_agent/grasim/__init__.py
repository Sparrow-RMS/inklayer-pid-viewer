"""The client's backend (Grasim): signing in with its token, and the push of nodes and worksheets. Off unless GRASIM_BASE_URL is set."""
import os


def base_url():
    return (os.environ.get('GRASIM_BASE_URL') or '').strip().rstrip('/')


def enabled():
    return bool(base_url())
