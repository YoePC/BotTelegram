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

  it("ranks only decisive finished matches with explicit robot IDs", async () => {
    const t = convexTest(schema, modules);
    for (const [id, name] of [[111, "Dueño A"], [222, "Dueño B"], [333, "Dueño C"]] as const) {
      await t.mutation(internal.users.register, { telegram_id: id, first_name: name });
    }
    const robotA = Number(await t.mutation(internal.robots.create, {
      name: "Robo A", description: "", owner_telegram_id: 111,
    }));
    const robotB = Number(await t.mutation(internal.robots.create, {
      name: "Robo B", description: "", owner_telegram_id: 222,
    }));
    const robotC = Number(await t.mutation(internal.robots.create, {
      name: "Robo C", description: "", owner_telegram_id: 333,
    }));
    const competitionId = await t.mutation(internal.competitions.create, {
      name: "Liga de robots", description: "",
      starts_at: new Date(Date.now() + 86400000).toISOString(),
      ends_at: new Date(Date.now() + 172800000).toISOString(), created_by: 999,
    });
    for (const [robotId, telegramId] of [[robotA, 111], [robotB, 222]] as const) {
      await t.mutation(internal.competitions.registerRobot, {
        competition_id: competitionId, robot_id: robotId, telegram_id: telegramId,
      });
    }
    const create = (a: number, b: number) => t.mutation(internal.matches.create, {
      title: "Robo A vs Robo B", game: "GalloFight",
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      admin_id: 999, competition_id: competitionId,
      robot_a_id: a, robot_b_id: b,
    });
    const decided = await create(robotA, robotB);
    expect(await t.mutation(internal.matches.publishResult, {
      match_id: Number(decided), winner: "Robo A", details: "Falta el ID del ganador",
      admin_id: 999,
    })).toBe("winner_robot_required");
    expect(await t.mutation(internal.matches.publishResult, {
      match_id: Number(decided), winner: "Robo A", winner_robot_id: robotA,
      details: "Victoria", admin_id: 999,
    })).toBe("ok");

    const pending = await create(robotA, robotB);
    expect(await t.query(internal.robots.getLeaderboard, { limit: 10 })).toHaveLength(3);
    const draw = await create(robotA, robotB);
    expect(await t.mutation(internal.matches.publishResult, {
      match_id: Number(draw), winner: "Empate", details: "Empate",
      admin_id: 999,
    })).toBe("ok");

    const legacy = await t.mutation(internal.matches.create, {
      title: "Robo A vs Robo B", game: "GalloFight",
      scheduled_at: new Date(Date.now() + 86400000).toISOString(), admin_id: 999,
    });
    expect(await t.mutation(internal.matches.publishResult, {
      match_id: Number(legacy), winner: "Robo A", details: "Histórico sin IDs",
      admin_id: 999,
    })).toBe("ok");

    const global = await t.query(internal.robots.getLeaderboard, { limit: 10 });
    expect(global).toHaveLength(3);
    expect(global[0]).toMatchObject({
      rank: 1, robot_id: robotA, wins: 1, losses: 0, played: 1, win_rate: 100,
    });
    expect(global[1]).toMatchObject({
      rank: 2, robot_id: robotB, wins: 0, losses: 1, played: 1, win_rate: 0,
    });
    expect(global[2]).toMatchObject({
      rank: 3, robot_id: robotC, wins: 0, losses: 0, played: 0, win_rate: 0,
    });
    const byCompetition = await t.query(internal.robots.getCompetitionLeaderboard, {
      competition_id: competitionId, limit: 10,
    });
    expect(byCompetition).not.toBeNull();
    if (byCompetition === null) throw new Error("Expected competition leaderboard");
    expect(byCompetition).toHaveLength(2);
    expect(byCompetition[0]).toMatchObject({ robot_id: robotA, wins: 1, losses: 0 });
    expect(byCompetition[1]).toMatchObject({ robot_id: robotB, wins: 0, losses: 1 });
    expect(await t.query(internal.robots.getCompetitionLeaderboard, {
      competition_id: 999999, limit: 10,
    })).toBeNull();
    const pendingMatch = await t.query(internal.matches.getForBetting, { match_id: Number(pending) });
    expect(pendingMatch?.status).toBe("scheduled");
  });

  it("requires two distinct registered participants for a competition match", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, { telegram_id: 501, first_name: "Dueño" });
    const robotId = Number(await t.mutation(internal.robots.create, {
      name: "Único", description: "", owner_telegram_id: 501,
    }));
    const competitionId = await t.mutation(internal.competitions.create, {
      name: "Copa", description: "",
      starts_at: new Date(Date.now() + 86400000).toISOString(),
      ends_at: new Date(Date.now() + 172800000).toISOString(), created_by: 999,
    });
    await t.mutation(internal.competitions.registerRobot, {
      competition_id: competitionId, robot_id: robotId, telegram_id: 501,
    });
    const base = {
      title: "Único vs Otro", game: "GalloFight",
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      admin_id: 999, competition_id: competitionId,
    };
    await expect(t.mutation(internal.matches.create, {
      ...base, robot_a_id: robotId,
    })).rejects.toThrow("Debes indicar ambos robots participantes");
    await expect(t.mutation(internal.matches.create, {
      ...base, robot_a_id: robotId, robot_b_id: robotId,
    })).rejects.toThrow("Los dos participantes deben ser robots distintos");
  });

});
