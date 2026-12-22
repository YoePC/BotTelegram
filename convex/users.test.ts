/// <reference types="vite/client" />

import { convexTest } from "convex-test";
import { describe, expect, it } from "vitest";
import { internal } from "./_generated/api";
import schema from "./schema";

const modules = import.meta.glob("./**/*.ts");

describe("Convex administrative user queries", () => {
  it("lists users newest first with pagination and optional ban filter", async () => {
    const t = convexTest(schema, modules);
    await t.run(async ctx => {
      await ctx.db.insert("users", {
        telegram_id: 101, first_name: "Ana", username: "ana",
        is_banned: false, created_at: "2026-12-20T10:00:00.000Z",
      });
      await ctx.db.insert("users", {
        telegram_id: 102, first_name: "Beto", username: "beto",
        is_banned: true, created_at: "2026-12-21T10:00:00.000Z",
      });
      await ctx.db.insert("users", {
        telegram_id: 103, first_name: "Carla", username: "carla",
        is_banned: false, created_at: "2026-12-22T10:00:00.000Z",
      });
    });

    const page = await t.query(internal.users.listAdmin, { limit: 2, offset: 0 });
    expect(page.map(user => user.telegram_id)).toEqual([103, 102]);
    expect(page[0]).not.toHaveProperty("_id");
    expect(await t.query(internal.users.listAdmin, { banned_only: true }))
      .toMatchObject([{ telegram_id: 102, is_banned: true }]);
    expect(await t.query(internal.users.listAdmin, { banned_only: false }))
      .toHaveLength(2);
  });

  it("searches Telegram ID, username, first name and display name case-insensitively", async () => {
    const t = convexTest(schema, modules);
    await t.run(async ctx => {
      await ctx.db.insert("users", {
        telegram_id: 456789, first_name: "María", username: "GalloFan",
        display_name: "El Campeón", is_banned: false, created_at: "2026-12-22",
      });
    });
    expect(await t.query(internal.users.searchAdmin, { term: "gallofan" }))
      .toMatchObject([{ telegram_id: 456789 }]);
    expect(await t.query(internal.users.searchAdmin, { term: "CAMPEÓN" }))
      .toMatchObject([{ telegram_id: 456789 }]);
    expect(await t.query(internal.users.searchAdmin, { term: "4567" }))
      .toMatchObject([{ telegram_id: 456789 }]);
    expect(await t.query(internal.users.searchAdmin, { term: "  " })).toEqual([]);
  });

  it("counts all users and separately counts banned or active users", async () => {
    const t = convexTest(schema, modules);
    await t.run(async ctx => {
      await ctx.db.insert("users", { telegram_id: 1, first_name: "Uno", is_banned: false });
      await ctx.db.insert("users", { telegram_id: 2, first_name: "Dos", is_banned: true });
      await ctx.db.insert("users", { telegram_id: 3, first_name: "Tres" });
    });
    expect(await t.query(internal.users.countAdmin, {})).toBe(3);
    expect(await t.query(internal.users.countAdmin, { banned_only: true })).toBe(1);
    expect(await t.query(internal.users.countAdmin, { banned_only: false })).toBe(2);
  });
});
