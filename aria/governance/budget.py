"""Durable spending authority for offline rehearsals, in integer millionths of the declared currency."""
from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from uuid import UUID, uuid4

from aria.brain.accounting import UnitRates
from aria.brain.types import AccountingEvidence, Reply, settlement_usage


@dataclass(frozen=True, slots=True)
class BudgetApproval:
    ledger_id: str
    authorization_id: str
    project_id: str
    currency: str
    pricing_version: str
    limit_micros: int
    expires_at: int
    max_attempts: int
    rates: UnitRates


@dataclass(frozen=True, slots=True)
class Grant:
    ledger_id: str
    authorization_id: str
    execution_id: str


@dataclass(frozen=True, slots=True)
class Execution:
    ledger: "BudgetLedger"
    grant: Grant


def _uuid(value):
    if type(value) is not str or str(UUID(value)) != value:
        raise ValueError("Invalid reference.")


def _digest(db, ledger):
    locations = []
    for path in (ledger.database, ledger.witness):
        stat = path.stat()
        if not stat.st_ino:
            raise ValueError("Stable local file identity required.")
        locations.append((str(path.resolve()), stat.st_dev, stat.st_ino))
    h = hashlib.sha256(json.dumps([ledger.identity, locations]).encode("utf-8"))
    for table in ("authority", "attempt"):
        h.update(table.encode("ascii"))
        for row in db.execute(f"SELECT * FROM {table} ORDER BY 1"):
            h.update(json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
    return h.hexdigest()


@dataclass(frozen=True, slots=True)
class BudgetLedger:
    database: Path
    witness: Path
    identity: str

    @classmethod
    def create_simulation(cls, database, witness):
        """Explicit administrative provisioning. Never invoked by open or runtime startup."""
        a, b = Path(database).resolve(), Path(witness).resolve()
        if a == b or a.parent.drive != b.parent.drive or a.exists() or b.exists():
            raise ValueError("Two unused same-volume paths required.")
        created = []
        try:
            for p in (a, b):
                with p.open("xb"):
                    created.append(p)
            ledger = cls(a, b, str(uuid4()))
            with ledger._connection() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE authority (id TEXT PRIMARY KEY, project TEXT, currency TEXT, "
                           "pricing TEXT, ceiling INTEGER, expiry INTEGER, attempts INTEGER, rates TEXT, revoked INTEGER)")
                db.execute("CREATE TABLE attempt (id TEXT PRIMARY KEY, authority TEXT NOT NULL REFERENCES authority(id), "
                           "state TEXT NOT NULL, amount INTEGER NOT NULL, disposition TEXT)")
                db.execute("CREATE TABLE witness.checkpoint (id TEXT PRIMARY KEY, digest TEXT NOT NULL)")
                db.execute("INSERT INTO witness.checkpoint VALUES (?,?)", (ledger.identity, _digest(db, ledger)))
                db.commit()
            return ledger
        except BaseException:
            for path in created:
                path.unlink(missing_ok=True)
            raise

    @classmethod
    def open(cls, database, witness, identity):
        _uuid(identity)
        ledger = cls(Path(database).resolve(), Path(witness).resolve(), identity)
        with ledger._transaction():
            pass
        return ledger

    @contextmanager
    def _connection(self):
        try:
            with closing(sqlite3.connect(self.database.as_uri()+"?mode=rw", uri=True,
                                         timeout=0.25, isolation_level=None)) as db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("ATTACH DATABASE ? AS witness", (self.witness.as_uri()+"?mode=rw",))
                for schema in ("main", "witness"):
                    # Multi-file SQLite commits require rollback journals and a disk-backed main database.
                    if db.execute(f"PRAGMA {schema}.journal_mode").fetchone() != ("delete",):
                        raise ValueError("Unsupported ledger journal.")
                    db.execute(f"PRAGMA {schema}.synchronous=FULL")
                yield db
        except (sqlite3.Error, OSError):
            raise ValueError("Budget ledger unavailable.") from None

    @contextmanager
    def _transaction(self, *, write=False):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id,digest FROM witness.checkpoint").fetchall()
            if row != [(self.identity, _digest(db, self))]:
                raise ValueError("Budget custody mismatch.")
            yield db
            if write:
                db.execute("UPDATE witness.checkpoint SET digest=?", (_digest(db, self),))
            db.commit()

    def approve(self, approval: BudgetApproval):
        """Import a distinct synthetic human-decision record bound to this provisioned ledger."""
        if type(approval) is not BudgetApproval or approval.ledger_id != self.identity:
            raise ValueError("Wrong budget authority.")
        _uuid(approval.authorization_id)
        _uuid(approval.project_id)
        if (type(approval.currency) is not str or not re.fullmatch("[A-Z]{3}",approval.currency)
                or type(approval.pricing_version) is not str
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}",approval.pricing_version)
                or type(approval.rates) is not UnitRates):
            raise ValueError("Invalid pricing policy.")
        if not all(type(n) is int and 0 < n < 2**63 for n in
                   (approval.limit_micros, approval.expires_at, approval.max_attempts, approval.rates.upper_bound())):
            raise ValueError("Invalid budget limits.")
        if approval.expires_at <= time.time():
            raise ValueError("Expired approval.")
        with self._transaction(write=True) as db:
            db.execute("INSERT INTO authority VALUES (?,?,?,?,?,?,?,?,0)", (
                approval.authorization_id, approval.project_id, approval.currency, approval.pricing_version,
                approval.limit_micros, approval.expires_at, approval.max_attempts, json.dumps(astuple(approval.rates))))

    def revoke(self, authority_id):
        with self._transaction(write=True) as db:
            if db.execute("UPDATE authority SET revoked=1 WHERE id=?", (authority_id,)).rowcount != 1:
                raise ValueError("Unknown approval.")

    @staticmethod
    def _active(db, authority_id):
        a = db.execute("SELECT ceiling,expiry,attempts,rates,revoked FROM authority WHERE id=?", (authority_id,)).fetchone()
        if a is None or a[4] or a[1] <= time.time():
            raise ValueError("Inactive authorization.")
        return a

    def issue(self, authority_id):
        """Synthetic approval of one execution. A client cannot mint a row by reconstructing a Grant."""
        with self._transaction(write=True) as db:
            a = self._active(db, authority_id)
            if db.execute("SELECT count(*) FROM attempt WHERE authority=?", (authority_id,)).fetchone()[0] >= a[2]:
                raise ValueError("Attempt limit reached.")
            grant = Grant(self.identity, authority_id, str(uuid4()))
            db.execute("INSERT INTO attempt (id,authority,state,amount) VALUES (?,?,'issued',0)", (grant.execution_id, authority_id))
            return grant

    def _transition(self, db, grant, before, after, amount):
        if type(grant) is not Grant or grant.ledger_id != self.identity:
            raise ValueError("Invalid execution grant.")
        changed = db.execute("UPDATE attempt SET state=?,amount=COALESCE(?,amount) "
                             "WHERE id=? AND authority=? AND state=?",
                             (after,amount,grant.execution_id,grant.authorization_id,before))
        if changed.rowcount != 1:
            raise ValueError("Execution grant unavailable.")

    def reserve(self, grant):
        with self._transaction(write=True) as db:
            a = self._active(db, grant.authorization_id)
            cap = UnitRates(*json.loads(a[3])).upper_bound()
            exposure = db.execute("SELECT COALESCE(SUM(amount),0) FROM attempt WHERE authority=?",
                                  (grant.authorization_id,)).fetchone()[0]
            if exposure + cap > a[0]:
                raise ValueError("Insufficient headroom.")
            self._transition(db,grant,"issued","reserved",cap)

    def handoff(self, grant):
        with self._transaction(write=True) as db:
            self._active(db,grant.authorization_id)
            self._transition(db,grant,"reserved","dispatched",None)

    def abandon(self, grant):
        """A pre-handoff attempt is consumed. Only its monetary reservation is released."""
        with self._transaction(write=True) as db:
            self._transition(db,grant,"reserved","abandoned",0)

    def _void_before_post(self, grant):
        # Only the adapter that completed the handoff transaction but has not entered post may call this.
        with self._transaction(write=True) as db:
            self._transition(db, grant, "dispatched", "abandoned", 0)

    @staticmethod
    def _has_disposition(db):
        return any(column[1] == "disposition" for column in db.execute("PRAGMA table_info(attempt)"))

    def _record_hold(self, grant: Grant, evidence: AccountingEvidence):
        """Record a fixed reason without changing the committed state or reserved amount."""
        if type(evidence) is not AccountingEvidence or evidence not in (
                AccountingEvidence.INSUFFICIENT, AccountingEvidence.CONTRADICTORY):
            raise ValueError("Invalid hold disposition.")
        with self._transaction(write=True) as db:
            if type(grant) is not Grant or grant.ledger_id != self.identity:
                raise ValueError("Invalid execution grant.")
            if not self._has_disposition(db):
                # A verified pre-R2 simulation upgrades inside the witnessed transaction.
                db.execute("ALTER TABLE attempt ADD COLUMN disposition TEXT")
            updated = db.execute(
                "UPDATE attempt SET disposition=? WHERE id=? AND authority=? "
                "AND state='dispatched' AND disposition IS NULL",
                (evidence.value, grant.execution_id, grant.authorization_id))
            if updated.rowcount != 1:
                raise ValueError("Unavailable dispatched reservation.")

    def _settle(self, grant, reply: Reply):
        """Internal to the validated response path. A dispatched attempt can settle at most once."""
        with self._transaction(write=True) as db:
            encoded = db.execute("SELECT rates FROM authority WHERE id=?", (grant.authorization_id,)).fetchone()
            if encoded is None:
                raise ValueError("Unknown approval.")
            rates = UnitRates(*json.loads(encoded[0]))
            charge = rates.estimate(settlement_usage(reply))
            if not 0 <= charge <= rates.upper_bound():
                raise ValueError("Charge exceeds reservation.")
            if self._has_disposition(db):
                held = db.execute("SELECT disposition FROM attempt WHERE id=?", (grant.execution_id,)).fetchone()
                if held and held[0] is not None:
                    raise ValueError("Unresolved accounting evidence.")
            self._transition(db,grant,"dispatched","settled",charge)

    def inspect(self, authority_id):
        with self._transaction() as db:
            a=db.execute("SELECT project,currency,pricing,ceiling,expiry,attempts,revoked,rates FROM authority WHERE id=?",
                         (authority_id,)).fetchone()
            if a is None:
                raise ValueError("Unknown approval.")
            disposition = "disposition" if self._has_disposition(db) else "NULL"
            rows = db.execute(f"SELECT id,state,amount,{disposition} FROM attempt "
                              "WHERE authority=? ORDER BY id", (authority_id,)).fetchall()
        attempts = [{"execution_id": ident, "state": state, "amount_micros": amount,
                     "accounting_disposition": reason or ("awaiting_evidence" if state == "dispatched" else state)}
                    for ident, state, amount, reason in rows]
        held=sum(n for _,state,n,_ in rows if state in ("reserved","dispatched"))
        spent=sum(n for _,state,n,_ in rows if state=="settled")
        return {"ledger_id":self.identity,"authorization_id":authority_id,"project_id":a[0],"currency":a[1],
                "pricing_version":a[2],"limit_micros":a[3],"expires_at":a[4],"max_attempts":a[5],
                "revoked":bool(a[6]),"rates_micros_per_token":json.loads(a[7]),"model":"gpt-6-luna",
                "mode":"offline_simulation","held_micros":held,"spent_micros":spent,
                "available_micros":a[3]-held-spent,"attempts":attempts}
