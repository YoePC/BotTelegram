/// <reference types="vite/client" />

import { convexTest } from "convex-test";
import { describe, expect, it } from "vitest";
import { internal } from "./_generated/api";
import schema from "./schema";

const modules = import.meta.glob("./**/*.ts");

describe("leaderboards and competition statistics", () => {
  it("ranks users by wins and excludes banned users", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, { telegram_id: 11, first_name: "Ana" });
    await t.mutation(internal.users.register, { telegram_id: 22, first_name: "Luis" });
    await t.mutation(internal.users.register, { telegram_id: 33, first_name: "Bloqueado" });
    await t.run(async (ctx) => {
      const user = await ctx.db.query("users")
        .withIndex("by_telegram_id", q => q.eq("telegram_id", 33)).unique();
      if (!user) throw new Error("Missing user fixture");
      await ctx.db.patch(user._id, { is_banned: true });
      const fixtures = [
        { id: 1, user_id: 11, status: "won" },
        { id: 2, user_id: 11, status: "won" },
        { id: 3, user_id: 11, status: "lost" },
        { id: 4, user_id: 22, status: "won" },
        { id: 5, user_id: 33, status: "won" },
      ];
      for (const row of fixtures) {
        await ctx.db.insert("bets", {
          ...row, match_id: 1, robot_side: "A", amount: 10,
        });
      }
    });
    const rows = await t.query(internal.bets.getLeaderboard, { limit: 10 });
    expect(rows).toHaveLength(2);
    expect(rows[0]).toMatchObject({
      rank: 1, user_id: 11, wins: 2, losses: 1, settled: 3, win_rate: 66.67,
    });
    expect(rows[1]).toMatchObject({
      rank: 2, user_id: 22, wins: 1, losses: 0, settled: 1, win_rate: 100,
    });
  });

  it("summarizes registered robots, matches, and results for a competition", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, { telegram_id: 101, first_name: "Dueño" });
    const competitionId = await t.mutation(internal.competitions.create, {
      name: "Copa de prueba", description: "Estadísticas",
      starts_at: new Date(Date.now() + 86400000).toISOString(),
      ends_at: new Date(Date.now() + 172800000).toISOString(),
      created_by: 999,
    });
    const robotId = await t.mutation(internal.robots.create, {
      name: "Robot Uno", description: "Prueba", owner_telegram_id: 101,
    });
    await t.mutation(internal.competitions.registerRobot, {
      competition_id: competitionId, robot_id: Number(robotId), telegram_id: 101,
    });
    const matchId = await t.mutation(internal.matches.create, {
      title: "Robot Uno vs Robot Dos", game: "GalloFight",
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      admin_id: 999, competition_id: competitionId,
    });
    await t.run(async (ctx) => {
      const match = await ctx.db.query("matches")
        .withIndex("by_legacy_id", q => q.eq("id", matchId)).unique();
      if (!match) throw new Error("Missing match fixture");
      await ctx.db.patch(match._id, { status: "finished" });
      await ctx.db.insert("results", {
        id: 1, match_id: matchId, winner: "Robot Uno", details: "Final",
        published_by: 999,
      });
    });
    const stats = await t.query(internal.competitions.getStats, {
      competition_id: competitionId,
    });
    expect(stats).toMatchObject({
      competition_id: competitionId, name: "Copa de prueba",
      registered_robots: 1, total_matches: 1, finished_matches: 1,
      live_matches: 0, scheduled_matches: 0, results_count: 1,
    });
    expect(await t.query(internal.competitions.getStats, { competition_id: 9999 })).toBeNull();
  });
});
