import { estimatedGrassNetworkReward } from "./grassEstimatedRewards";

test("uses historic desktop conversion for reported network points only", () => {
  expect(estimatedGrassNetworkReward(954.9871)).toBeCloseTo(23.39718395, 8);
  expect(estimatedGrassNetworkReward(0)).toBe(0);
});

test("does not imply an estimate when no valid observation exists", () => {
  expect(estimatedGrassNetworkReward(null)).toBeNull();
  expect(estimatedGrassNetworkReward(undefined)).toBeNull();
  expect(estimatedGrassNetworkReward(-1)).toBeNull();
  expect(estimatedGrassNetworkReward(NaN)).toBeNull();
});
