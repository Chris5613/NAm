import { pokeIdleDropFeed, unreadPokeIdleQuantity } from "./pokeIdleNotifications";
test("counts unread rare item quantities, ignores history and clears dismissed events", () => {
  const feed = pokeIdleDropFeed([{username:"Cloud97", dropNotifications:[{id:"1",quantity:2},{id:"2",quantity:1}], rareDropLots:[{quantity:100}]}]);
  expect(unreadPokeIdleQuantity(feed,new Set())).toBe(3);
  expect(unreadPokeIdleQuantity(feed,new Set(["cloud97:1"]))).toBe(1);
  expect(unreadPokeIdleQuantity(feed,new Set(["cloud97:1","cloud97:2"]))).toBe(0);
  expect(unreadPokeIdleQuantity([...feed,...feed],new Set())).toBe(3);
});
