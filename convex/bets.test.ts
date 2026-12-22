/// <reference types="vite/client" />

import { convexTest } from "convex-test";
import { describe, expect, it } from "vitest";
import { internal } from "./_generated/api";
import schema from "./schema";

const modules = import.meta.glob("./**/*.ts");

async function createMatch(t: ReturnType<typeof convexTest>): Promise<number> {
  const matchId = await t.mutation(internal.matches.create, {
    title: "Robot Rojo vs Robot Azul",
    game: "GalloFight",
    scheduled_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
    admin_id: 999,
  });
  if (typeof matchId !== "number") throw new Error("Could not create test match");
  return matchId;
}

describe("Convex betting and wallet flows", () => {
  it("debits the wallet, matches an opposite bet, and settles the winner once", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, {
      telegram_id: 101, first_name: "Usuario A",
    });
    await t.mutation(internal.users.register, {
      telegram_id: 202, first_name: "Usuario B",
    });
    const matchId = await createMatch(t);

    const placed = await t.mutation(internal.bets.placeBet, {
      match_id: matchId, user_id: 101, side: "A", amount: 100,
    });
    expect(placed).toMatchObject({ status: "waiting", amount: 100, side: "A" });
    if (placed.status !== "waiting") throw new Error("Expected waiting bet");

    const walletAfterPlace = await t.query(internal.bets.getWallet, { telegram_id: 101 });
    expect(walletAfterPlace?.balance).toBe(900);

    const accepted = await t.mutation(internal.bets.acceptBet, {
      bet_id: placed.bet_id, user_id: 202,
    });
    expect(accepted).toMatchObject({ status: "matched", amount: 100, side: "B" });

    const settled = await t.mutation(internal.matches.publishResult, {
      match_id: matchId, winner: "Robot Rojo", details: "Resultado de prueba", admin_id: 999,
    });
    expect(settled).toBe("ok");

    const winnerWallet = await t.query(internal.bets.getWallet, { telegram_id: 101 });
    const loserWallet = await t.query(internal.bets.getWallet, { telegram_id: 202 });
    expect(winnerWallet?.balance).toBe(1090);
    expect(loserWallet?.balance).toBe(900);

    const winnerBets = await t.query(internal.bets.listUserBets, { user_id: 101 });
    const loserBets = await t.query(internal.bets.listUserBets, { user_id: 202 });
    expect(winnerBets[0].status).toBe("won");
    expect(loserBets[0].status).toBe("lost");

    const stats = await t.query(internal.bets.getUserBetStats, { user_id: 101 });
    expect(stats).toMatchObject({
      total: 1, wins: 1, losses: 0, refunds: 0, open: 0,
      settled: 1, won_stake: 100, lost_stake: 0, win_rate: 100,
    });
    const results = await t.query(internal.matches.listResults, { limit: 10 });
    expect(results[0]).toMatchObject({
      match_id: matchId, winner: "Robot Rojo", title: "Robot Rojo vs Robot Azul",
      game: "GalloFight",
    });

    const commissions = await t.query(internal.bets.getCommissions, {});
    expect(commissions).toEqual({ total: 10, pairs: 1 });

    const duplicateSettlement = await t.mutation(internal.matches.publishResult, {
      match_id: matchId, winner: "Robot Rojo", details: "Segundo intento", admin_id: 999,
    });
    expect(duplicateSettlement).toBe("already_finished");
    const walletAfterRetry = await t.query(internal.bets.getWallet, { telegram_id: 101 });
    expect(walletAfterRetry?.balance).toBe(1090);
  });

  it("rejects invalid stakes without changing the wallet", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, {
      telegram_id: 303, first_name: "Usuario C",
    });
    const matchId = await createMatch(t);

    const result = await t.mutation(internal.bets.placeBet, {
      match_id: matchId, user_id: 303, side: "A", amount: 15,
    });
    expect(result).toEqual({ status: "invalid_amount" });

    const wallet = await t.query(internal.bets.getWallet, { telegram_id: 303 });
    expect(wallet?.balance).toBe(1000);
  });

  it("refunds an unmatched waiting bet when a match goes live", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, {
      telegram_id: 404, first_name: "Usuario D",
    });
    const matchId = await createMatch(t);

    const placed = await t.mutation(internal.bets.placeBet, {
      match_id: matchId, user_id: 404, side: "B", amount: 200,
    });
    expect(placed.status).toBe("waiting");

    const started = await t.mutation(internal.matches.setLive, {
      match_id: matchId, admin_id: 999,
    });
    expect(started).toEqual({ status: "ok", refunded: 1 });

    const wallet = await t.query(internal.bets.getWallet, { telegram_id: 404 });
    expect(wallet?.balance).toBe(1000);
    const bets = await t.query(internal.bets.listUserBets, { user_id: 404 });
    expect(bets[0].status).toBe("refunded");
  });

  it("grants the virtual recharge only after the cooldown", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, {
      telegram_id: 505, first_name: "Usuario E",
    });
    await t.run(async (ctx) => {
      const wallet = await ctx.db.query("wallets")
        .withIndex("by_telegram_id", q => q.eq("telegram_id", 505)).unique();
      if (!wallet) throw new Error("Wallet fixture missing");
      await ctx.db.patch(wallet._id, {
        balance: 0,
        depleted_at: new Date(Date.now() - 21 * 60 * 1000).toISOString(),
      });
    });

    const result = await t.mutation(internal.bets.claimRecharge, { telegram_id: 505 });
    expect(result).toEqual(["ok", 500]);
    const wallet = await t.query(internal.bets.getWallet, { telegram_id: 505 });
    expect(wallet?.balance).toBe(500);
  });
  it("aggregates user bet statuses and ignores canceled bets", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, {
      telegram_id: 606, first_name: "Usuario F",
    });
    const matchId = await createMatch(t);
    await t.run(async (ctx) => {
      const statuses = ["won", "lost", "refunded", "waiting", "matched", "canceled"];
      for (let index = 0; index < statuses.length; index++) {
        await ctx.db.insert("bets", {
          id: index + 1, match_id: matchId, user_id: 606, robot_side: "A",
          amount: (index + 1) * 10, status: statuses[index],
        });
      }
    });
    const stats = await t.query(internal.bets.getUserBetStats, { user_id: 606 });
    expect(stats).toEqual({
      user_id: 606, total: 5, wins: 1, losses: 1, refunds: 1, open: 2,
      settled: 2, won_stake: 10, lost_stake: 20, refunded_stake: 30,
      open_stake: 90, win_rate: 50,
    });
    const history = await t.query(internal.bets.listUserBets, { user_id: 606 });
    expect(history).toHaveLength(5);
    expect(history.some(row => row.status === "canceled")).toBe(false);
  });


  it("requires an explicit winner robot ID for matches with registered participants", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, { telegram_id: 681, first_name: "Dueño A" });
    await t.mutation(internal.users.register, { telegram_id: 682, first_name: "Dueño B" });
    const robotA = Number(await t.mutation(internal.robots.create, {
      name: "Alpha", description: "", owner_telegram_id: 681,
    }));
    const robotB = Number(await t.mutation(internal.robots.create, {
      name: "Beta", description: "", owner_telegram_id: 682,
    }));
    const matchId = await t.mutation(internal.matches.create, {
      title: "Alpha vs Beta", game: "GalloFight",
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      admin_id: 999, robot_a_id: robotA, robot_b_id: robotB,
    });
    expect(await t.mutation(internal.matches.publishResult, {
      match_id: Number(matchId), winner: "Alpha", details: "Resultado", admin_id: 999,
    })).toBe("winner_robot_required");
  });

  it("settles bets by participant robot IDs rather than title text", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.users.register, { telegram_id: 701, first_name: "Dueño A" });
    await t.mutation(internal.users.register, { telegram_id: 702, first_name: "Dueño B" });
    await t.mutation(internal.users.register, { telegram_id: 703, first_name: "Apostador A" });
    await t.mutation(internal.users.register, { telegram_id: 704, first_name: "Apostador B" });
    const robotA = Number(await t.mutation(internal.robots.create, {
      name: "Alpha", description: "", owner_telegram_id: 701,
    }));
    const robotB = Number(await t.mutation(internal.robots.create, {
      name: "Beta", description: "", owner_telegram_id: 702,
    }));
    const matchId = await t.mutation(internal.matches.create, {
      title: "Beta vs Alpha", game: "GalloFight",
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      admin_id: 999, robot_a_id: robotA, robot_b_id: robotB,
    });
    const matchForBetting = await t.query(internal.matches.getForBetting, {
      match_id: Number(matchId),
    });
    expect(matchForBetting).toMatchObject({ robot_a_id: robotA, robot_b_id: robotB });
    const betA = await t.mutation(internal.bets.placeBet, {
      match_id: Number(matchId), user_id: 703, side: "A", amount: 100,
    });
    if (betA.status !== "waiting") throw new Error("Expected first bet to wait");
    await t.mutation(internal.bets.acceptBet, { bet_id: betA.bet_id, user_id: 704 });
    expect(await t.mutation(internal.matches.publishResult, {
      match_id: Number(matchId), winner: "Beta", winner_robot_id: robotB,
      details: "Beta ganó aunque el título muestre otro orden", admin_id: 999,
    })).toBe("ok");
    const winnerBets = await t.query(internal.bets.listUserBets, { user_id: 704 });
    const loserBets = await t.query(internal.bets.listUserBets, { user_id: 703 });
    expect(winnerBets[0].status).toBe("won");
    expect(loserBets[0].status).toBe("lost");
  });

});
