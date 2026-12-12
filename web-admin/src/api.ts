import type {Role} from "./types";
export interface Session {baseUrl:string;siteId:string;userId:string;token:string;role:Role}
export class ApiError extends Error {constructor(public status:number,message:string){super(message);this.name="ApiError";}}
export function apiClient(s:Session,onUnauthorized?:()=>void){
 let base=s.baseUrl;while(base.endsWith("/"))base=base.slice(0,-1);
 const root="/api/v1/admin/sites/"+encodeURIComponent(s.siteId);
 async function request<T>(path:string,init:RequestInit={}):Promise<T>{
  const headers=new Headers(init.headers);headers.set("Authorization","Bearer "+s.token);headers.set("X-Site-User-ID",s.userId);
  if(init.body&&!headers.has("Content-Type"))headers.set("Content-Type","application/json");
  let res:Response;try{res=await fetch(base+path,{...init,headers,credentials:"omit",cache:"no-store"});}catch{throw new ApiError(0,"无法连接 Edge API，请检查网络与反向代理。");}
 if(!res.ok){let detail=res.statusText;try{const body=await res.json();const raw=body?.detail;if(typeof raw==="string")detail=raw;else if(Array.isArray(raw))detail=raw.map((e:any)=>e?.msg??JSON.stringify(e)).join("；");}catch{}if(res.status===401){onUnauthorized?.();detail=detail&&detail!==res.statusText?detail+"（身份验证失败或令牌过期，请重新连接。）":"身份验证失败或令牌过期，请重新连接。";}if(res.status===403){detail=detail&&detail!==res.statusText?detail+"（当前账号没有执行此操作的权限。）":"当前账号没有执行此操作的权限。";}throw new ApiError(res.status,detail||("HTTP "+res.status));}
  if(res.status===204)return undefined as T;return res.json() as Promise<T>;
 }
 return {get:<T,>(p:string)=>request<T>(p),post:<T,>(p:string,b?:unknown)=>request<T>(p,{method:"POST",body:b===undefined?undefined:JSON.stringify(b)}),put:<T,>(p:string,b:unknown)=>request<T>(p,{method:"PUT",body:JSON.stringify(b)}),site:(p:string)=>root+p};
}
