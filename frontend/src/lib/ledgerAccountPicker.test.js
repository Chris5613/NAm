import { filteredAccounts } from "./ledgerAccountPicker";
const accounts = [
  {id:"cash",name:"Cash",type:"asset"},
  {id:"investments",name:"Investments",type:"asset"},
  {id:"expense",name:"Operating Expense",type:"expense"},
  {id:"suppliesExpense",name:"Operating Expense (legacy supplies)",type:"expense"},
  {id:"platform:kryptex",name:"Kryptex",type:"asset"},
  {id:"balance:asset:project:pokeidle",name:"PokeIdle",type:"asset"},
  {id:"equipment:gpu",name:"GPU",type:"asset"}
];
test("search aliases and alphabetical groups preserve posting IDs",()=>{
  expect(filteredAccounts(accounts,"supplies").flatMap(g=>g.accounts).map(a=>a.id)).toEqual(["expense"]);
  expect(filteredAccounts(accounts,"","platform")[0].accounts.map(a=>a.id)).toEqual(["platform:kryptex","balance:asset:project:pokeidle"]);
  expect(filteredAccounts(accounts,"bank")[0].accounts[0].id).toBe("cash");
  expect(filteredAccounts(accounts,"","equipment")[0].accounts[0].id).toBe("equipment:gpu");
});
test("old supplies entries still have their original selectable account",()=>{
  expect(filteredAccounts(accounts,"","expense","suppliesExpense")[0].accounts.map(a=>a.id)).toEqual(["expense","suppliesExpense"]);
});
