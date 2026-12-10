"""Disponibilita' condivisa tra Stokka, negozio web e cassa (POS), in Python puro.

Principio: la giacenza fisica e' quella di Stokka (`on_hand`). Chi vende (negozio online, cassa)
prima PRENOTA, cosi' due canali non vendono lo stesso pezzo. Una prenotazione resta valida finche'
Stokka non mostra il pezzo come uscito: si chiude solo quando arriva una lettura di giacenza
scattata DOPO la conferma, altrimenti per un attimo il pezzo risulterebbe di nuovo disponibile.

Limite dichiarato: i dati vivono in memoria (classe `StockLedger`). In Frappe vanno persistiti: vedi
omnichannel/README.md.
"""
import threading
import time
from dataclasses import dataclass, field


class StockError(Exception):
	pass


class Insufficient(StockError):
	def __init__(self, sku, wanted, available):
		super().__init__(f"{sku}: richiesti {wanted}, disponibili {available}")
		self.sku, self.wanted, self.available = sku, wanted, available


@dataclass
class Hold:
	ref: str
	sku: str
	qty: int
	channel: str
	created: float
	expires: float | None = None  # None = non scade (es. vendita di cassa gia' avvenuta)
	confirmed_at: float | None = None  # il pezzo e' uscito
	booked_at: float | None = None  # Stokka lo ha registrato: da qui basta una lettura successiva per chiudere


@dataclass
class Rules:
	safety: int = 0  # scorta che non si vende online
	shares: dict = field(default_factory=dict)  # canale -> % del disponibile (somma <= 100); vuoto = condiviso
	counter_channels: tuple = ("pos",)  # canali che ignorano scorta di sicurezza e quote (il pezzo e' in mano al cliente)


class StockLedger:
	def __init__(self, rules: Rules | None = None, clock=time.time):
		self.rules = rules or Rules()
		if sum(self.rules.shares.values()) > 100:
			raise ValueError("le quote dei canali superano il 100%")
		self._on_hand: dict = {}
		self._holds: dict = {}
		self._clock = clock
		self._lock = threading.RLock()

	# ---- giacenza da Stokka
	def update_on_hand(self, snapshot: dict, fetched_at: float | None = None):
		"""Registra una lettura di giacenza (sku -> qty) e chiude le prenotazioni confermate prima di essa."""
		at = self._clock() if fetched_at is None else fetched_at
		with self._lock:
			for sku, qty in snapshot.items():
				if int(qty) < 0:
					raise StockError(f"{sku}: giacenza negativa da Stokka")
			self._on_hand.update({s: int(q) for s, q in snapshot.items()})
			for ref in [r for r, h in self._holds.items() if h.booked_at is not None and h.booked_at <= at]:
				del self._holds[ref]

	def on_hand(self, sku):
		return self._on_hand.get(sku, 0)

	# ---- calcolo
	def _live_holds(self, sku):
		now = self._clock()
		return [h for h in self._holds.values() if h.sku == sku and (h.expires is None or h.expires > now or h.confirmed_at is not None)]

	def held(self, sku, channel=None):
		with self._lock:
			return sum(h.qty for h in self._live_holds(sku) if channel is None or h.channel == channel)

	def pool(self, sku) -> int:
		"""Pezzi vendibili da tutti i canali: giacenza meno prenotazioni."""
		with self._lock:
			return max(0, self.on_hand(sku) - self.held(sku))

	def available(self, sku, channel) -> int:
		with self._lock:
			if channel in self.rules.counter_channels:
				return self.pool(sku)
			sellable = max(0, self.pool(sku) - self.rules.safety)
			share = self.rules.shares.get(channel)
			if share is None:
				return sellable
			# quota del canale sul totale vendibile, meno quanto il canale ha gia' prenotato
			# le prenotazioni dei canali senza quota (es. cassa) riducono la base; quelle dei canali con quota
			# pesano solo sulla quota del proprio canale
			unshared = sum(h.qty for h in self._live_holds(sku) if h.channel not in self.rules.shares)
			base = max(0, self.on_hand(sku) - self.rules.safety - unshared)
			quota = base * share // 100
			return max(0, min(sellable, quota - self.held(sku, channel)))

	# ---- prenotazioni
	def reserve(self, ref, sku, qty, channel, ttl=None, force=False):
		"""Prenota. Idempotente sullo stesso `ref`. `force=True` per vendite gia' avvenute (cassa): puo'
		portare la disponibilita' sotto zero e va segnalato da `shortfalls()`."""
		qty = int(qty)
		if qty <= 0:
			raise StockError("quantita' non positiva")
		with self._lock:
			old = self._holds.get(ref)
			if old:
				if (old.sku, old.qty, old.channel) != (sku, qty, channel):
					raise StockError(f"il riferimento {ref} esiste gia' con dati diversi")
				return old
			avail = self.available(sku, channel)
			if qty > avail and not force:
				raise Insufficient(sku, qty, avail)
			h = Hold(ref, sku, qty, channel, self._clock(), None if ttl is None else self._clock() + ttl)
			self._holds[ref] = h
			return h

	def pin(self, ref):
		"""Toglie la scadenza: l'ordine e' stato accettato, il pezzo resta impegnato fino alla spedizione."""
		with self._lock:
			h = self._holds.get(ref)
			if h:
				h.expires = None
			return h is not None

	def release(self, ref):
		"""Annulla senza che il pezzo sia uscito (ordine annullato, pagamento fallito)."""
		with self._lock:
			return self._holds.pop(ref, None) is not None

	def confirm_out(self, ref, booked=True):
		"""Il pezzo e' uscito (spedito / venduto alla cassa).

		`booked=True` (spedizione dal magazzino Stokka): Stokka stesso registra l'uscita, la prenotazione
		si chiude alla prima lettura di giacenza successiva. `booked=False` (vendita di cassa): Stokka non
		ne sa ancora nulla; la prenotazione resta finche' non si chiama `mark_booked`.
		"""
		with self._lock:
			h = self._holds.get(ref)
			if not h:
				raise StockError(f"prenotazione {ref} inesistente")
			now = self._clock()
			if h.confirmed_at is None:
				h.confirmed_at = now
				h.expires = None
			if booked and h.booked_at is None:
				h.booked_at = now
			return h

	def mark_booked(self, ref):
		"""L'uscita e' stata registrata in Stokka (rettifica o vendita al banco)."""
		with self._lock:
			h = self._holds.get(ref)
			if not h:
				raise StockError(f"prenotazione {ref} inesistente")
			if h.confirmed_at is None:
				raise StockError(f"{ref}: l'uscita non e' stata confermata")
			h.booked_at = self._clock()
			return h

	def pending_booking(self):
		"""Uscite avvenute che Stokka non ha ancora registrato: sku -> pezzi (da mandare a Stokka)."""
		with self._lock:
			out = {}
			for h in self._holds.values():
				if h.confirmed_at is not None and h.booked_at is None:
					out[h.sku] = out.get(h.sku, 0) + h.qty
			return out

	def purge_expired(self):
		with self._lock:
			now = self._clock()
			gone = [r for r, h in self._holds.items() if h.confirmed_at is None and h.expires is not None and h.expires <= now]
			for r in gone:
				del self._holds[r]
			return gone

	def shortfalls(self):
		"""SKU con piu' pezzi impegnati che giacenza: vendite di cassa oltre il disponibile, da riconciliare."""
		with self._lock:
			skus = {h.sku for h in self._holds.values()} | set(self._on_hand)
			return {s: self.held(s) - self.on_hand(s) for s in skus if self.held(s) > self.on_hand(s)}

	def snapshot(self, channel):
		with self._lock:
			skus = set(self._on_hand) | {h.sku for h in self._holds.values()}
			return {s: self.available(s, channel) for s in sorted(skus)}
