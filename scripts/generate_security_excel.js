const fs = require('fs');
const path = require('path');

let ExcelJS;
try {
    ExcelJS = require('exceljs');
} catch {
    ExcelJS = require(path.resolve(__dirname, '..', 'selenium-tests', 'node_modules', 'exceljs'));
}

function styleHeader(row) {
    row.font = { name: 'Segoe UI', size: 11, bold: true, color: { argb: 'FFFFFFFF' } };
    row.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FF1F4E79' } };
    row.alignment = { vertical: 'middle', horizontal: 'center', wrapText: true };
    row.height = 24;
}

function autofit(ws) {
    ws.columns.forEach(col => {
        let max = 12;
        col.eachCell({ includeEmpty: true }, cell => {
            const len = cell.value ? cell.value.toString().length : 0;
            if (len > max) max = Math.min(len, 55);
        });
        col.width = max + 3;
    });
}

const sevColors = {
    Critical: 'FFF8D7DA',
    High: 'FFFDE2E4',
    Medium: 'FFFFF3CD',
    Low: 'FFD1ECF1',
    Info: 'FFE2E3E5'
};

async function buildWorkbook(outPath, data) {
    const wb = new ExcelJS.Workbook();

    const ws1 = wb.addWorksheet('Security Findings');
    styleHeader(ws1.addRow([
        'ID', 'Severity', 'Vulnerability Type', 'File Path', 'Endpoint',
        'Description', 'Exploitation Scenario', 'Impact', 'Recommended Fix', 'Source'
    ]));
    for (const f of data.findings) {
        const row = ws1.addRow([
            f.id, f.severity, f.type, f.file, f.endpoint,
            f.description, f.scenario, f.impact, f.fix, f.source
        ]);
        const c = row.getCell(2);
        c.font = { bold: true };
        if (sevColors[f.severity]) {
            c.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: sevColors[f.severity] } };
        }
    }
    autofit(ws1);

    const ws2 = wb.addWorksheet('Endpoint Inventory');
    styleHeader(ws2.addRow(['Endpoint', 'HTTP Method', 'Authentication Required', 'Expected Roles', 'Controller/File Path']));
    for (const ep of data.endpoints) {
        ws2.addRow([ep.endpoint, ep.method, ep.auth_required, ep.expected_roles, ep.controller]);
    }
    autofit(ws2);

    const ws3 = wb.addWorksheet('Dependency Vulnerabilities');
    styleHeader(ws3.addRow(['Declared Package', 'Installed Version', 'Pinned', 'Risk Level', 'Findings / Notes', 'Recommended Fix']));
    for (const d of data.deps) {
        const row = ws3.addRow([d.package, d.installed_version, d.pinned, d.risk, d.notes, d.recommendation]);
        const c = row.getCell(4);
        if (sevColors[d.risk]) {
            c.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: sevColors[d.risk] } };
        }
    }
    autofit(ws3);

    const ws4 = wb.addWorksheet('Risk Summary');
    styleHeader(ws4.addRow(['Metric', 'Value']));
    const summaryRows = [
        ['Assessment Date (UTC)', new Date().toISOString()],
        ['Total Findings', data.findings.length],
        ['Critical', data.counts.Critical || 0],
        ['High', data.counts.High || 0],
        ['Medium', data.counts.Medium || 0],
        ['Low', data.counts.Low || 0],
        ['Total API Endpoints Discovered', data.endpoints.length],
        ['Declared Python Dependencies', data.deps.length],
        ['Overall Security Score', `${data.score}/100`]
    ];
    summaryRows.forEach(r => ws4.addRow(r));
    autofit(ws4);

    await wb.xlsx.writeFile(outPath);
}

async function main() {
    const jsonPath = process.argv[2];
    const outDir = process.argv[3];
    const data = JSON.parse(fs.readFileSync(jsonPath, 'utf8'));
    await buildWorkbook(path.join(outDir, 'endpoint-inventory.xlsx'), data);
    await buildWorkbook(path.join(outDir, 'findings.xlsx'), data);
    console.log('Security Excel workbooks generated in:', outDir);
}

main().catch(err => {
    console.error(err);
    process.exit(1);
});
