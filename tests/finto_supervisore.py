"""Un finto supervisore BACnet per le prove del carico COV (7.24).

Si iscrive al COV di N punti di un dispositivo (notifiche confermate o no) e conta
le notifiche che arrivano; con `slow_s` risponde in ritardo alle confermate e con
`silent=True` non risponde affatto (supervisore sovraccarico). Gira nel suo loop.
"""
import asyncio
import ipaddress

from bacpypes3.apdu import SimpleAckPDU, SubscribeCOVRequest
from bacpypes3.app import Application
from bacpypes3.pdu import Address
from bacpypes3.primitivedata import ObjectIdentifier

from core import bacnet as bn


class _Bms(Application):
    counts = None
    slow_s = 0.0
    silent = False

    async def do_ConfirmedCOVNotificationRequest(self, apdu):
        self.counts["confirmed"] += 1
        if self.silent:
            return
        if self.slow_s:
            await asyncio.sleep(self.slow_s)
        await self.response(SimpleAckPDU(context=apdu))

    async def do_UnconfirmedCOVNotificationRequest(self, apdu):
        self.counts["unconfirmed"] += 1


class FakeSupervisor:
    def __init__(self, ip, port, instance=4190001):
        self.loop = bn.LoopThread("finto-supervisore")
        self.counts = {"confirmed": 0, "unconfirmed": 0}
        interface = ipaddress.ip_interface(f"{ip}/8")

        async def build():
            app = _Bms.from_object_list([bn._client_device(instance, 3.0, "Finto supervisore"),
                                         bn.ip_port(interface, port)])
            app.counts = self.counts
            await asyncio.sleep(0.2)
            return app

        self.app = self.loop.call(build(), 10)

    def subscribe(self, address, instances, confirmed, lifetime=600):
        """Iscrizione COV ai punti analog-input `instances` del dispositivo `address`."""
        async def run():
            for n in instances:
                request = SubscribeCOVRequest(
                    subscriberProcessIdentifier=n, monitoredObjectIdentifier=ObjectIdentifier(("analog-input", n)),
                    issueConfirmedNotifications=bool(confirmed), lifetime=int(lifetime))
                request.pduDestination = Address(address)
                answer = await self.app.request(request)
                assert answer is not None and not hasattr(answer, "errorClass"), answer

        self.loop.call(run(), 30)

    def set(self, slow_s=None, silent=None):
        if slow_s is not None:
            self.app.slow_s = slow_s
        if silent is not None:
            self.app.silent = silent

    def total(self):
        return self.counts["confirmed"] + self.counts["unconfirmed"]

    def close(self):
        async def close():
            self.app.close()

        try:
            self.loop.call(close(), 5)
        finally:
            self.loop.stop()
