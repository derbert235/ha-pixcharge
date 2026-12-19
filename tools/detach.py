#!/usr/bin/env python3
"""Startet ein Programm in einer neuen Prozess-Session (setsid).

Damit bleibt das Programm am Leben, wenn eine umgebende Shell-Skriptsuite
per SIGTERM gegen die Prozessgruppe abgeräumt wird (z. B. wenn ein
Agent-Harness ein Time-out auslöst). Der PID bleibt erhalten (execv).

Nutzung:  python3 detach.py <programm> [argument ...]
"""
import os
import sys

if len(sys.argv) < 2:
    sys.exit("detach.py: kein Programm angegeben")
os.setsid()
os.execvp(sys.argv[1], sys.argv[1:])
