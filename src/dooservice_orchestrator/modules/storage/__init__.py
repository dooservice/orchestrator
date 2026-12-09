"""Backup storage: destinations, their credentials, and where each copy landed.

The orchestrator holds every storage credential and signs the URLs agents upload with,
so a server never holds a key to the place its backups end up.
"""
