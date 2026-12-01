import {describe,it,expect} from "vitest";
import {canManageSite,canPlaceLegalHold,canReadSite,canReleaseLegalHold} from "../src/permissions";
import {capacityTrendCoordinates,capacityTrendPoints} from "../src/capacityChart";
import type {CapacitySnapshot} from "../src/types";

describe("site role capability matrix",()=>{
 it("keeps read-only users from write operations",()=>{
  expect(canReadSite("viewer")).toBe(true);
  expect(canPlaceLegalHold("viewer")).toBe(false);
  expect(canManageSite("viewer")).toBe(false);
  expect(canReleaseLegalHold("viewer")).toBe(false);
 });
 it("allows operators to place but not release legal holds",()=>{
  expect(canPlaceLegalHold("operator")).toBe(true);
  expect(canReleaseLegalHold("operator")).toBe(false);
  expect(canManageSite("operator")).toBe(false);
 });
 it("limits governance actions to site admins",()=>{
  expect(canManageSite("site_admin")).toBe(true);
  expect(canReleaseLegalHold("site_admin")).toBe(true);
 });
});
describe("capacity trend projection",()=>{
 const snapshot=(sampled_at:string,used:number,total=100):CapacitySnapshot=>({
  sampled_at,volume_total_bytes:total,volume_used_bytes:used,volume_free_bytes:total-used,
  indexed_recording_bytes:used,reserved_bytes:0,quota_bytes:null,quota_enabled:false,
 });
 it("sorts samples chronologically and clamps percentages",()=>{
  const points=capacityTrendPoints([snapshot("2026-01-02T00:00:00Z",150),snapshot("2026-01-01T00:00:00Z",25)]);
  expect(points.map(x=>x.usedPercent)).toEqual([25,100]);
 });
 it("drops invalid samples and returns stable SVG coordinates",()=>{
  const points=capacityTrendPoints([snapshot("not-a-date",30),snapshot("2026-01-01T00:00:00Z",50)]);
  expect(points).toHaveLength(1);
  expect(capacityTrendCoordinates(points)).toContain(",");
  expect(capacityTrendCoordinates([])).toBe("");
 });
});
