// Smart House <-> C-TeCH Energy Agent Google Sheets Bridge (Apps Script Web App)
// Paste into Google Sheet -> Extensions -> Apps Script -> Deploy -> New deployment -> Web app
// Execute as: Me | Who has access: Anyone

function jsonOut(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function doGet(e) {
  try {
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var range = (e && e.parameter && e.parameter.range) ? e.parameter.range : "Relay!A2:G11";
    var values = ss.getRange(range).getValues();
    return jsonOut({ ok: true, range: range, values: values });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err) });
  }
}

function doPost(e) {
  try {
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var body = JSON.parse(e.postData.contents || "{}");
    var action = body.action || "";

    if (action === "live" && body.row) {
      ss.getRange("Live!A2:K2").setValues([body.row]);
      return jsonOut({ ok: true, action: "live" });
    }

    if (action === "trend" && body.row) {
      var sh = ss.getSheetByName("Trend");
      if (sh) sh.appendRow(body.row);
      return jsonOut({ ok: true, action: "trend" });
    }

    if (action === "relays" && body.values) {
      ss.getRange("Relay!D2:F11").setValues(body.values);
      return jsonOut({ ok: true, action: "relays" });
    }

    if (action === "update" && body.range && body.values) {
      ss.getRange(body.range).setValues(body.values);
      return jsonOut({ ok: true, action: "update", range: body.range });
    }

    return jsonOut({ ok: false, error: "Unknown action" });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err) });
  }
}
