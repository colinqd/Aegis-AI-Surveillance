const fs = require("node:fs");

const reportPath = process.argv[2] || "npm-audit.json";
if (!fs.existsSync(reportPath)) {
  console.error(`Audit report not found: ${reportPath}`);
  process.exit(2);
}

const report = JSON.parse(fs.readFileSync(reportPath, "utf8"));
const vulnerabilities = Object.entries(report.vulnerabilities || {}).map(([name, item]) => ({
  name,
  severity: item.severity,
  isDirect: item.isDirect,
  range: item.range,
  fixAvailable: item.fixAvailable,
  via: (item.via || []).map(advisory => typeof advisory === "string" ? advisory : ({
    name: advisory.name,
    title: advisory.title,
    url: advisory.url,
    range: advisory.range,
  })),
}));

console.log(JSON.stringify({
  metadata: report.metadata?.vulnerabilities || {},
  vulnerabilities,
}, null, 2));
