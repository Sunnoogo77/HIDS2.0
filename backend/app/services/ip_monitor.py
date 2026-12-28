"""Surveillance d'une adresse : une connexion avec elle existe-t-elle ?"""
import ipaddress

from app.core.clock import iso, utcnow
from app.core.logging import logger
from app.db.models import MonitoredIP
from app.db.session import read_tx, write_tx
from app.events import store
from app.services.connections import net_connections


def same_address(a: str, b: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Compare des adresses, pas du texte : 10.0.0.1 n'est pas 10.0.0.15."""
    try:
        address = ipaddress.ip_address(a.split("%", 1)[0])
    except ValueError:
        return False
    return (getattr(address, "ipv4_mapped", None) or address) == b


def connections_with(ip: str) -> list[dict]:
    wanted = ipaddress.ip_address(ip)
    return [
        {"status": c.status, "local_port": c.laddr.port if c.laddr else None, "remote_port": c.raddr.port}
        for c in net_connections() if c.raddr and same_address(c.raddr.ip, wanted)
    ]


def scan_ip(item_id: int, force: bool = False) -> None:
    with read_tx() as db:
        item = db.get(MonitoredIP, item_id)
        if item is None or (item.status != "active" and not force):
            return
        ip = item.ip
    try:
        found, error = connections_with(ip), None
    except Exception as exc:
        logger.warning("Connexions illisibles (%s)", exc)
        found, error = [], f"connexions illisibles ({type(exc).__name__})"

    with write_tx() as db:
        item = db.get(MonitoredIP, item_id)
        if item is None:
            return
        previous = item.last_status if isinstance(item.last_status, dict) else {}
        now = utcnow()
        item.last_scan = now
        active = None if error else bool(found)
        item.last_status = {"is_active": active, "connections": found[:20], "error": error, "checked_at": iso(now)}
        target = {"kind": "ip", "id": item.id, "ip": item.ip}
        if error:
            if previous.get("error") != error:
                store.append(db, category="ip", action="scan_failed", severity="medium",
                             message=f"L'adresse {item.ip} n'est plus vérifiée : {error}", target=target)
        elif active != bool(previous.get("is_active")):
            store.append(
                db, category="ip", action="connected" if active else "disconnected",
                severity="medium" if active else "info",
                message=f"Connexion active avec {item.ip}" if active else f"Plus de connexion avec {item.ip}",
                target=target, details={"connections": found[:20]})
