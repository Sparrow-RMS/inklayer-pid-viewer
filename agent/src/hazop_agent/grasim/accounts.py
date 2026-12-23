"""Where a person's Grasim client comes from. A stand-in: sign-in is built separately (docs/handoff-grasim-frontend.md)."""
import os

from .client import Client, SignInNeeded


def client_for(user_id):
    """A Client that acts as this person; SignInNeeded when there is no token."""
    # shortcut: one token from the environment, for testing only; whoever builds sign-in replaces this with the signed-in person's token
    if not os.environ.get('GRASIM_TOKEN'):
        raise SignInNeeded()
    return Client(token=lambda: os.environ['GRASIM_TOKEN'])
