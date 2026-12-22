import { internalMutation, internalQuery } from "./_generated/server";
import { v } from "convex/values";

const now = () => new Date().toISOString();

async function nextId(ctx: any, table: "bets" | "wallet_transactions") {
  const last = await ctx.db.query(table).withIndex("by_legacy_id").order("desc").first();
  return (last?.id ?? 0) + 1;
}

function bettingTimeOpen(value: string): boolean {
  const scheduled = value.trim();
  if (!scheduled) return false;
  // Las fechas con zona explícita se comparan como instantes.
  if (/(Z|[+-]\d{2}:?\d{2})$/i.test(scheduled)) {
    const timestamp = Date.parse(scheduled);
    return Number.isFinite(timestamp) && Date.now() < timestamp;
  }
  // Las fechas sin zona siguen la regla histórica: hora local de Cuba.
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Havana", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date());
  const get = (type: string) => parts.find(part => part.type === type)?.value ?? "00";
  const localNow = `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}:${get("second")}`;
  const normalized = scheduled.replace(" ", "T").slice(0, 19);
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(normalized) && localNow < normalized;
}

async function getOpenMatch(ctx: any, matchId: number) {
  const match = await ctx.db.query("matches")
    .withIndex("by_legacy_id", (q: any) => q.eq("id", matchId)).unique();
  if (!match || match.status !== "scheduled" || !bettingTimeOpen(match.scheduled_at)) return null;
  if (match.competition_id !== undefined) {
    const competition = await ctx.db.query("competitions")
      .withIndex("by_legacy_id", (q: any) => q.eq("id", match.competition_id)).unique();
    if (!competition || competition.status !== "registration") return null;
  }
  return match;
}

async function debitWallet(ctx: any, userId: number, amount: number, details: string, kind = "bet_lock") {
  const wallet = await ctx.db.query("wallets")
    .withIndex("by_telegram_id", (q: any) => q.eq("telegram_id", userId)).unique();
  if (!wallet || wallet.balance < amount) return false;
  const balance = wallet.balance - amount;
  await ctx.db.patch(wallet._id, {
    balance, depleted_at: balance === 0 ? now() : wallet.depleted_at,
  });
  await ctx.db.insert("wallet_transactions", {
    id: await nextId(ctx, "wallet_transactions"), user_id: userId,
    amount: -amount, kind, details, created_at: now(),
  });
  return true;
}

export const placeBet = internalMutation({
  args: { match_id: v.number(), user_id: v.number(), side: v.string(), amount: v.number() },
  handler: async (ctx, args) => {
    const side = args.side.toUpperCase();
    if (!Number.isSafeInteger(args.amount) || args.amount < 10 || args.amount % 10 !== 0) return { status: "invalid_amount" };
    if (!["A", "B"].includes(side)) return { status: "invalid_side" };
    const match = await getOpenMatch(ctx, args.match_id);
    if (!match) {
      const exists = await ctx.db.query("matches").withIndex("by_legacy_id", q => q.eq("id", args.match_id)).unique();
      return { status: exists ? "betting_closed" : "match_not_found" };
    }
    if (match.title.split(/\s+vs\.?\s+/i).length !== 2) return { status: "invalid_match_title" };
    const user = await ctx.db.query("users").withIndex("by_telegram_id", q => q.eq("telegram_id", args.user_id)).unique();
    if (!user) return { status: "user_not_found" };
    if (user.is_banned) return { status: "user_banned" };
    const existing = await ctx.db.query("bets").withIndex("by_match", q => q.eq("match_id", args.match_id)).collect();
    if (existing.some(row => row.user_id === args.user_id)) return { status: "already_bet" };
    if (!await debitWallet(ctx, args.user_id, args.amount, `Apuesta en Tope #${args.match_id}`)) return { status: "insufficient_balance" };
    const id = await nextId(ctx, "bets");
    await ctx.db.insert("bets", {
      id, match_id: args.match_id, user_id: args.user_id, robot_side: side,
      amount: args.amount, status: "waiting", created_at: now(),
    });
    return { status: "waiting", bet_id: id, opponent_user_id: null, amount: args.amount, side };
  },
});

export const raiseBet = internalMutation({
  args: { bet_id: v.number(), user_id: v.number(), new_amount: v.number() },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.new_amount) || args.new_amount < 10 || args.new_amount % 10 !== 0) return { status: "invalid_amount" };
    const bet = await ctx.db.query("bets").withIndex("by_legacy_id", q => q.eq("id", args.bet_id)).unique();
    if (!bet || bet.user_id !== args.user_id) return { status: "bet_not_found" };
    if (bet.status !== "waiting") return { status: "not_waiting" };
    if (!await getOpenMatch(ctx, bet.match_id)) return { status: "betting_closed" };
    const old = bet.amount;
    if (args.new_amount <= old) return { status: "not_increased" };
    const difference = args.new_amount - old;
    if (!await debitWallet(ctx, args.user_id, difference, `Aumento de apuesta #${args.bet_id} en Tope #${bet.match_id}`, "bet_raise")) {
      return { status: "insufficient_balance" };
    }
    await ctx.db.patch(bet._id, { amount: args.new_amount });
    return { status: "waiting", bet_id: args.bet_id, opponent_user_id: null, old_amount: old,
      amount: args.new_amount, difference, side: bet.robot_side };
  },
});

export const listOpenBets = internalQuery({
  args: { match_id: v.number() },
  handler: async (ctx, args) => {
    const bets = await ctx.db.query("bets").withIndex("by_match_status", q =>
      q.eq("match_id", args.match_id).eq("status", "waiting")).collect();
    const output = [];
    for (const bet of bets.sort((a, b) => a.id - b.id)) {
      const user = await ctx.db.query("users").withIndex("by_telegram_id", q => q.eq("telegram_id", bet.user_id)).unique();
      if (!user) continue;
      output.push({ id: bet.id, match_id: bet.match_id, user_id: bet.user_id,
        robot_side: bet.robot_side, amount: bet.amount, first_name: user.first_name,
        display_name: user.display_name, username: user.username });
    }
    return output;
  },
});

export const acceptBet = internalMutation({
  args: { bet_id: v.number(), user_id: v.number() },
  handler: async (ctx, args) => {
    const bet = await ctx.db.query("bets").withIndex("by_legacy_id", q => q.eq("id", args.bet_id)).unique();
    if (!bet) return { status: "bet_not_found" };
    if (bet.status !== "waiting") return { status: "not_available" };
    if (bet.user_id === args.user_id) return { status: "own_bet" };
    if (!await getOpenMatch(ctx, bet.match_id)) return { status: "betting_closed" };
    const user = await ctx.db.query("users").withIndex("by_telegram_id", q => q.eq("telegram_id", args.user_id)).unique();
    if (!user) return { status: "user_not_found" };
    if (user.is_banned) return { status: "user_banned" };
    const existing = await ctx.db.query("bets").withIndex("by_match", q => q.eq("match_id", bet.match_id)).collect();
    if (existing.some(row => row.user_id === args.user_id)) return { status: "already_bet" };
    if (!await debitWallet(ctx, args.user_id, bet.amount, `Aceptación de apuesta #${args.bet_id} en Tope #${bet.match_id}`)) {
      return { status: "insufficient_balance" };
    }
    const opposite = bet.robot_side === "A" ? "B" : "A";
    const acceptedId = await nextId(ctx, "bets");
    await ctx.db.insert("bets", {
      id: acceptedId, match_id: bet.match_id, user_id: args.user_id, robot_side: opposite,
      amount: bet.amount, status: "matched", opponent_bet_id: bet.id, created_at: now(),
    });
    await ctx.db.patch(bet._id, { status: "matched", opponent_bet_id: acceptedId });
    return { status: "matched", bet_id: bet.id, accepted_bet_id: acceptedId,
      match_id: bet.match_id, amount: bet.amount, opponent_user_id: bet.user_id, side: opposite };
  },
});

export const getMarket = internalQuery({
  args: { match_id: v.number() },
  handler: async (ctx, args) => {
    const rows = await ctx.db.query("bets").withIndex("by_match_status", q =>
      q.eq("match_id", args.match_id).eq("status", "waiting")).collect();
    const grouped = new Map<string, { robot_side: string; amount: number; total: number }>();
    for (const row of rows) {
      const key = `${row.robot_side}:${row.amount}`;
      const item = grouped.get(key) ?? { robot_side: row.robot_side, amount: row.amount, total: 0 };
      item.total++;
      grouped.set(key, item);
    }
    return [...grouped.values()].sort((a, b) => b.amount - a.amount || a.robot_side.localeCompare(b.robot_side));
  },
});

export const listUserBets = internalQuery({
  args: { user_id: v.number(), limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 20)));
    const bets = await ctx.db.query("bets").withIndex("by_user", q => q.eq("user_id", args.user_id)).collect();
    const matches = await ctx.db.query("matches").collect();
    const titles = new Map(matches.map(row => [row.id, row]));
    return bets.filter(row => titles.has(row.match_id) && !["cancelled", "canceled"].includes(row.status))
      .sort((a, b) => b.id - a.id).slice(0, limit)
      .map(row => ({ ...row, title: titles.get(row.match_id)!.title, match_status: titles.get(row.match_id)!.status }));
  },
});

export const getUserBetStats = internalQuery({
  args: { user_id: v.number() },
  handler: async (ctx, args) => {
    const rows = await ctx.db.query("bets")
      .withIndex("by_user", q => q.eq("user_id", args.user_id)).collect();
    const bets = rows.filter(row => !["cancelled", "canceled"].includes(row.status));
    const wins = bets.filter(row => row.status === "won");
    const losses = bets.filter(row => row.status === "lost");
    const refunds = bets.filter(row => row.status === "refunded");
    const open = bets.filter(row => ["waiting", "matched"].includes(row.status));
    const sum = (items: typeof bets) => items.reduce((total, row) => total + row.amount, 0);
    const settled = wins.length + losses.length;
    return {
      user_id: args.user_id,
      total: bets.length,
      wins: wins.length,
      losses: losses.length,
      refunds: refunds.length,
      open: open.length,
      settled,
      won_stake: sum(wins),
      lost_stake: sum(losses),
      refunded_stake: sum(refunds),
      open_stake: sum(open),
      win_rate: settled === 0 ? 0 : Math.round((wins.length / settled) * 10000) / 100,
    };
  },
});

export const getLeaderboard = internalQuery({
  args: { limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 10)));
    const [users, bets] = await Promise.all([
      ctx.db.query("users").collect(), ctx.db.query("bets").collect(),
    ]);
    const byUser = new Map<number, { wins: number; losses: number; total: number }>();
    for (const bet of bets) {
      if (bet.status !== "won" && bet.status !== "lost") continue;
      const stats = byUser.get(bet.user_id) ?? { wins: 0, losses: 0, total: 0 };
      if (bet.status === "won") stats.wins++;
      else stats.losses++;
      stats.total++;
      byUser.set(bet.user_id, stats);
    }
    return users.filter(user => !user.is_banned).flatMap(user => {
      const stats = byUser.get(user.telegram_id);
      if (!stats || stats.total === 0) return [];
      return [{
        user_id: user.telegram_id, first_name: user.first_name,
        display_name: user.display_name, username: user.username,
        wins: stats.wins, losses: stats.losses, settled: stats.total,
        win_rate: Math.round((stats.wins / stats.total) * 10000) / 100,
      }];
    }).sort((a, b) => b.wins - a.wins || b.win_rate - a.win_rate ||
      a.losses - b.losses || a.user_id - b.user_id)
      .slice(0, limit).map((row, index) => ({ rank: index + 1, ...row }));
  },
});

export const getWallet = internalQuery({
  args: { telegram_id: v.number() },
  handler: async (ctx, args) => {
    const wallet = await ctx.db.query("wallets").withIndex("by_telegram_id", q =>
      q.eq("telegram_id", args.telegram_id)).unique();
    return wallet ? { balance: wallet.balance, depleted_at: wallet.depleted_at } : null;
  },
});

export const getCommissions = internalQuery({
  args: {},
  handler: async (ctx) => {
    const rows = await ctx.db.query("bet_commissions").collect();
    return { total: rows.reduce((sum, row) => sum + row.amount, 0), pairs: rows.length };
  },
});


export const claimRecharge = internalMutation({
  args: { telegram_id: v.number() },
  handler: async (ctx, args) => {
    const wallet = await ctx.db.query("wallets").withIndex("by_telegram_id", q =>
      q.eq("telegram_id", args.telegram_id)).unique();
    if (!wallet) return ["wallet_not_found", 0];
    if (wallet.balance > 0) return ["not_empty", wallet.balance];
    const activeBets = await ctx.db.query("bets").withIndex("by_user", q =>
      q.eq("user_id", args.telegram_id)).collect();
    if (activeBets.some(row => ["waiting", "matched"].includes(row.status))) return ["active_bets", 0];
    if (!wallet.depleted_at) {
      await ctx.db.patch(wallet._id, { depleted_at: now() });
      return ["waiting", 20];
    }
    const elapsed = Math.floor((Date.now() - Date.parse(wallet.depleted_at)) / 1000);
    if (!Number.isFinite(elapsed) || elapsed < 1200) return ["waiting", Math.max(1, 1200 - (Number.isFinite(elapsed) ? elapsed : 0))];
    await ctx.db.patch(wallet._id, { balance: 500, depleted_at: undefined });
    await ctx.db.insert("wallet_transactions", {
      id: await nextId(ctx, "wallet_transactions"), user_id: args.telegram_id,
      amount: 500, kind: "recharge", details: "Recarga gratuita de prueba", created_at: now(),
    });
    return ["ok", 500];
  },
});
