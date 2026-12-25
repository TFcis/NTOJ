async def dochange(db, rs):
    await db.execute("ALTER TABLE account ADD COLUMN timezone text NOT NULL DEFAULT ''")
    # Cached Account objects from before the migration have no time zone.
    async for key in rs.scan_iter(match="account@*"):
        await rs.delete(key)
    await rs.delete("acctlist")
