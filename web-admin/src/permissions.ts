import type {Role} from "./types";
export function canManageSite(role:Role):boolean{return role==="site_admin";}
export function canPlaceLegalHold(role:Role):boolean{return role==="operator"||role==="site_admin";}
export function canReleaseLegalHold(role:Role):boolean{return role==="site_admin";}
export function canReadSite(role:Role):boolean{return role==="viewer"||canPlaceLegalHold(role);}
export function canCommandPtz(role:Role):boolean{return role==="operator"||role==="site_admin";}
