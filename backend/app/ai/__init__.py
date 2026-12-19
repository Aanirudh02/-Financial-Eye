"""The AI layer: provider clients, evidence packs, validation and template fallbacks.

The AI never reads the database. Services build an evidence pack for the current company, the
model sees only that pack, and every text it writes is checked before anyone sees it.
"""
