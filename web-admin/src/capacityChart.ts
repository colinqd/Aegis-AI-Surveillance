import type {CapacitySnapshot} from "./types";
export interface CapacityTrendPoint {sampledAt:string;usedPercent:number}
export function capacityTrendPoints(snapshots:CapacitySnapshot[]):CapacityTrendPoint[]{
 return snapshots.filter(x=>Number.isFinite(Date.parse(x.sampled_at))&&Number.isFinite(x.volume_total_bytes)&&x.volume_total_bytes>0&&Number.isFinite(x.volume_used_bytes))
  .slice().sort((a,b)=>Date.parse(a.sampled_at)-Date.parse(b.sampled_at))
  .map(x=>({sampledAt:x.sampled_at,usedPercent:Math.max(0,Math.min(100,x.volume_used_bytes/x.volume_total_bytes*100))}));
}
export function capacityTrendCoordinates(points:CapacityTrendPoint[],width=640):string{
 if(!points.length)return "";
 const left=30,right=20,top=10,plotWidth=width-left-right,plotHeight=135;
 return points.map((point,index)=>{
  const x=left+(points.length===1?plotWidth/2:index/(points.length-1)*plotWidth);
  const y=top+(100-point.usedPercent)/100*plotHeight;
  return x.toFixed(1)+","+y.toFixed(1);
 }).join(" ");
}
