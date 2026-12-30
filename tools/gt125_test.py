#!/usr/bin/env python3
"""Outil d'essai du GT125, sans Home Assistant et sans dépendance (Python 3.11+).

Aucune commande ne modifie un réglage de thermostat.

    python3 tools/gt125_test.py ping 192.168.1.50
    python3 tools/gt125_test.py jumeler 192.168.1.50
    python3 tools/gt125_test.py identifier
    python3 tools/gt125_test.py mesurer
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import statistics
import sys
import time

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parents[1] / "custom_components/sinope")
)

import gt125
from gt125 import Register, protocol

# Hors du dépôt : ce fichier contient la clé qui donne accès au chauffage.
CONFIG = pathlib.Path.home() / ".gt125.json"

READS = (
    (Register.ROOM_TEMPERATURE, "température", protocol.decode_temperature),
    (Register.SETPOINT, "consigne", protocol.decode_temperature),
    (Register.HEAT_LEVEL, "chauffe %", protocol.decode_uint),
    (Register.MODE, "mode", protocol.decode_uint),
)


def load() -> dict:
    """Lire la configuration locale."""
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit("Pas encore jumelé : lance d'abord « jumeler ADRESSE_IP ».")


def save(config: dict) -> None:
    """Écrire la configuration, lisible par l'utilisateur seulement."""
    temporary = CONFIG.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        json.dump(config, file, indent=2, ensure_ascii=False)
    os.replace(temporary, CONFIG)


def make_client(config: dict) -> gt125.GT125Client:
    """Créer le client à partir de la configuration."""
    return gt125.GT125Client(
        config["host"], config["gateway_id"], config["api_key"], config["port"]
    )


async def cmd_ping(args: argparse.Namespace) -> None:
    """Vérifier que le GT125 répond localement."""
    if not await gt125.ping(args.host, args.port):
        sys.exit("Aucun GT125 ne répond à cette adresse.")
    print("Le GT125 répond.")


async def cmd_pair(args: argparse.Namespace) -> None:
    """Obtenir la clé API."""
    await cmd_ping(args)
    if CONFIG.exists() and input(f"{CONFIG} existe déjà. Remplacer? (o/n) ") != "o":
        return
    gateway_id = protocol.normalize_gateway_id(input("ID au dos du GT125 : "))
    print("Pèse sur le bouton WEB du GT125 (60 s)...", flush=True)
    key = await gt125.request_api_key(args.host, gateway_id, args.port)
    save(
        {
            "host": args.host,
            "port": args.port,
            "gateway_id": gateway_id,
            "api_key": key,
            "devices": {},
        }
    )
    print(f"Jumelé. La clé est dans {CONFIG} : ne la partage pas.")


async def cmd_identify(_: argparse.Namespace) -> None:
    """Trouver l'ID des thermostats, un à la fois."""
    config = load()
    client = make_client(config)
    while name := input("Nom du thermostat (vide pour terminer) : ").strip():
        print("Pèse sur les deux boutons du thermostat (60 s)...")
        try:
            async with client.session() as session:
                device_id = await session.wait_for_device(60)
        except TimeoutError:
            print("Rien reçu.")
            continue
        config["devices"][device_id] = name
        save(config)
        print(f"{name} : {device_id}")


async def read_all(session: gt125.Session, device_id: str, durations: list) -> str:
    """Lire les registres de base d'un thermostat."""
    values = []
    for register, label, decode in READS:
        start = time.perf_counter()
        try:
            values.append(f"{label} {decode(await session.read(device_id, register))}")
            durations.append(time.perf_counter() - start)
        except (gt125.DeviceError, ValueError) as err:
            values.append(f"{label} ERREUR ({err})")
    return ", ".join(values)


def summary(label: str, durations: list) -> None:
    """Afficher les temps en millisecondes."""
    if not durations:
        print(f"{label} : aucune lecture réussie")
        return
    values = [1000 * duration for duration in durations]
    print(
        f"{label} : médiane {statistics.median(values):.0f} ms, "
        f"max {max(values):.0f} ms, {len(values)} lectures"
    )


async def cmd_measure(args: argparse.Namespace) -> None:
    """Comparer une connexion par lecture à une connexion partagée."""
    config = load()
    if not config["devices"]:
        sys.exit("Aucun thermostat : lance d'abord « identifier ».")
    client = make_client(config)
    separate, shared = [], []
    for turn in range(args.tours):
        for device_id, name in config["devices"].items():
            async with client.session() as session:
                result = await read_all(session, device_id, shared)
            if turn == 0:
                print(f"{name} : {result}")
            start = time.perf_counter()
            try:
                async with client.session() as session:
                    await session.read(device_id, Register.SETPOINT)
                separate.append(time.perf_counter() - start)
            except gt125.DeviceError:
                pass
    print()
    summary("Connexion partagée (nouvelle méthode)", shared)
    summary("Une connexion par lecture (méthode actuelle)", separate)


def main() -> None:
    """Point d'entrée."""
    parser = argparse.ArgumentParser(description="Essais du GT125 en lecture seule")
    commands = parser.add_subparsers(required=True)
    for name, function in (("ping", cmd_ping), ("jumeler", cmd_pair)):
        command = commands.add_parser(name, help=function.__doc__)
        command.add_argument("host", help="adresse IP du GT125")
        command.add_argument("--port", type=int, default=protocol.DEFAULT_PORT)
        command.set_defaults(function=function)
    command = commands.add_parser("identifier", help=cmd_identify.__doc__)
    command.set_defaults(function=cmd_identify)
    command = commands.add_parser("mesurer", help=cmd_measure.__doc__)
    command.add_argument("--tours", type=int, default=5)
    command.set_defaults(function=cmd_measure)
    args = parser.parse_args()
    try:
        asyncio.run(args.function(args))
    except (gt125.GT125Error, gt125.FrameError) as err:
        sys.exit(f"Erreur : {err}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nArrêté.")


if __name__ == "__main__":
    main()
