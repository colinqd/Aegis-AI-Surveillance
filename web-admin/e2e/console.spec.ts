import {test,expect} from "@playwright/test";
import type {Page} from "@playwright/test";
async function mockSite(page:Page,role:"viewer"|"operator"|"site_admin"="site_admin"){
 await page.route("**/api/v1/admin/sites/site-123/me",route=>route.fulfill({json:{user_id:"user-1",site_id:"site-123",email:"admin@example.test",display_name:"Test Admin",role,expires_at:"2027-01-01T00:00:00Z"}}));
 await page.route("**/api/v1/admin/sites/site-123/storage",route=>route.fulfill({json:{volume:{total_bytes:2147483648,used_bytes:1073741824,free_bytes:1073741824,minimum_free_bytes:134217728},site_quota:{quota_bytes:0,used_bytes:0,reserved_bytes:0,enabled:false},recordings_by_status:[{status:"READY",count:3,size_bytes:1024}]}}));
 await page.route("**/api/v1/admin/sites/site-123/recordings?*",route=>route.fulfill({json:{total:0,limit:1,offset:0,recordings:[]}}));
 await page.route("**/api/v1/admin/sites/site-123/legal-holds?*",route=>route.fulfill({json:{legal_holds:[]}}));
 await page.route("**/api/v1/admin/sites/site-123/capacity-history?*",route=>route.fulfill({json:{site_id:"site-123",snapshots:[
  {sampled_at:"2026-11-29T09:00:00Z",volume_total_bytes:200,volume_used_bytes:100,volume_free_bytes:100,indexed_recording_bytes:80,reserved_bytes:5,quota_enabled:false},
  {sampled_at:"2026-11-29T10:00:00Z",volume_total_bytes:200,volume_used_bytes:120,volume_free_bytes:80,indexed_recording_bytes:90,reserved_bytes:5,quota_enabled:false}
 ]}}));
 await page.route("**/api/v1/admin/sites/site-123/events?*",route=>route.fulfill({json:{site_id:"site-123",total:1,limit:50,offset:0,events:[{event_id:"event-1",device_id:"device-1",event_type:"fall_detected",severity:"critical",confidence:0.98,started_at:"2026-11-29T10:00:00Z",summary:"Potential fall detected",recording_segments:[{segment_id:"segment-1",started_at:"2026-11-29T09:59:30Z",ended_at:"2026-11-29T10:00:15Z",size_bytes:1024,status:"READY",integrity_status:"OK"}]}]}}));
 await page.route("**/api/v1/admin/sites/site-123/retention-policies",route=>route.fulfill({json:{policies:[]}}));
 await page.route("**/api/v1/admin/sites/site-123/users",route=>route.fulfill({json:{users:[]}}));
 await page.route("**/api/v1/admin/sites/site-123/audit?*",route=>route.fulfill({json:{audit_events:[]}}));
}
async function connect(page:Page){
 await page.goto("/");
 await page.getByLabel("Site ID").fill("site-123");
 await page.getByLabel("Site User ID").fill("user-1");
 await page.getByLabel("Access Token").fill("test-token-not-real");
 await page.getByRole("button",{name:"连接站点"}).click();
}
test("console renders authenticated overview and event-to-recording timeline",async({page})=>{
 await mockSite(page,"site_admin");await connect(page);
 await expect(page.getByRole("heading",{name:"总览"})).toBeVisible();
 await expect(page.getByText("site_admin",{exact:true})).toBeVisible();
 await expect(page.getByRole("heading",{name:"NAS 容量趋势"})).toBeVisible();
 await page.getByRole("button",{name:"事件时间线"}).click();
 await expect(page.getByText("Potential fall detected")).toBeVisible();
 await expect(page.getByText("segment-…")).toBeVisible();
});
test("viewer does not receive site-admin controls",async({page})=>{
 await mockSite(page,"viewer");await connect(page);
 await page.getByRole("button",{name:"留存策略"}).click();
 await expect(page.getByText("仅 Site Admin 可修改。")).toBeVisible();
 await page.getByRole("button",{name:"管理与审计"}).click();
 await expect(page.getByText("需要 Site Admin 权限")).toBeVisible();
});
