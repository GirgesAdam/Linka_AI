import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium, expect } from "@playwright/test";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
const { webpack } = require("next/dist/compiled/webpack/webpack");
const dir = mkdtempSync(join(root, ".additional-device-browser-"));
let browser;
try {
  writeFileSync(join(dir, "loader.cjs"), `
    const ts = require("typescript");
    module.exports = function(source) {
      return ts.transpileModule(source, {compilerOptions: {
        module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX,
        target: ts.ScriptTarget.ES2022,
      }}).outputText;
    };
  `);
  writeFileSync(join(dir, "navigation.js"), `
    export const useRouter = () => ({replace() {}, refresh() {}});
    export const unstable_rethrow = () => {};
  `);
  writeFileSync(join(dir, "actions.js"), `
    export async function addAppointmentAdditionalService(data) {
      window.submissions.push(Object.fromEntries(data.entries()));
    }
  `);
  const actual = join(root, "src/app/(dashboard)/appointments/[appointmentId]/additional-service-form.tsx");
  writeFileSync(join(dir, "entry.js"), `
    import React from "react";
    import { createRoot } from "react-dom/client";
    import { AdditionalServiceForm } from ${JSON.stringify(actual.replaceAll("\\\\", "/"))};
    const service = (id, name, laser = true) => ({id, name, is_active: true,
      requires_laser_device: laser, price_minor: 20000, currency: "EGP"});
    const price = (device_key, device_name, price_minor) => ({
      service_id: "face", device_key, device_name, price_minor, configured: true, currency: "EGP"
    });
    const pkg = (id, device) => ({id, service_id:"face", patient_id:"patient", name:id,
      laser_device_key:device, status:"active", sessions_remaining:3,
      purchased_at:"2026-01-01T00:00:00Z", expires_at:null});
    window.submissions = [];
    createRoot(document.getElementById("root")).render(React.createElement(AdditionalServiceForm, {
      appointmentId:"appointment", patientId:"patient", primaryServiceId:"main",
      primaryLaserDeviceKey:"candela", appointmentStartAt:"2026-12-01T12:00:00Z",
      services:[service("main","Main"),service("face","Face"),service("skin","Skin",false)],
      devicePrices:[price("candela","Candela",20000),price("deka","Deka",32000)],
      patientPackages:[pkg("Candela package","candela"),pkg("Deka package","deka")],
      packageLoadFailed:false, packageOffers:[],
      pulseBalances:[{device_key:"candela",pulses_remaining:500},{device_key:"deka",pulses_remaining:80}],
      pulsePackOffers:[], pulseSettings:[{device_key:"deka",overage_price_minor:250,currency:"EGP"}]
    }));
  `);
  await new Promise((done, reject) => {
    const compiler = webpack({
      mode: "development", devtool: false, context: root, entry: join(dir,"entry.js"),
      output: {path:dir,filename:"bundle.js"}, resolve: {
        extensions:[".tsx",".ts",".js"], alias: {
          "@":join(root,"src"), "next/navigation$":join(dir,"navigation.js"),
          "./actions$":join(dir,"actions.js"),
        },
      },
      module:{rules:[{test:/\.tsx?$/,exclude:/node_modules/,use:join(dir,"loader.cjs")}]},
    });
    compiler.run((error, stats) => compiler.close(() => {
      if (error) reject(error);
      else if (stats.hasErrors()) reject(new Error(stats.toString({all:false,errors:true})));
      else done();
    }));
  });
  browser = await chromium.launch({ channel: process.env.CI ? undefined : "chrome", headless: true });
  for (let attempt=0; attempt<10; attempt++) {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => route.request().url() === "http://127.0.0.1:55399/" ?
      route.fulfill({contentType:"text/html",body:'<!doctype html><html lang="ar" dir="rtl"><div id="root"></div></html>'}) : route.abort());
    await page.goto("http://127.0.0.1:55399/");
    await page.addScriptTag({path:join(dir,"bundle.js")});
    const service = page.locator('select[name="service_id"]');
    const device = page.locator('select[name="laser_device_key"]');
    const button = page.locator("form button");
    const billing = page.locator('input[name="billing_method"]');
    await expect(button).toBeDisabled();
    await service.selectOption("face");
    await expect(device).toHaveValue("candela");
    await billing.nth(1).check();
    await page.locator('select').filter({has:page.locator('option[value="Candela package"]')}).selectOption("Candela package");
    await expect(button).toBeEnabled();
    await device.selectOption("deka");
    await expect(billing.nth(0)).toBeChecked();
    await expect(page.locator('input[name="patient_package_id"]')).toHaveValue("");
    await expect(page.locator("form")).toContainText(new Intl.NumberFormat("ar-EG",{style:"currency",currency:"EGP",maximumFractionDigits:0}).format(320));
    await billing.nth(1).check();
    await expect(page.locator('option[value="Candela package"]')).toHaveCount(0);
    await expect(button).toBeDisabled();
    await page.locator('select').filter({has:page.locator('option[value="Deka package"]')}).selectOption("Deka package");
    await expect(button).toBeEnabled();
    await billing.nth(3).check();
    await page.locator('input[name="pulses_used"]').fill("100");
    await expect(page.locator('input[name="pulse_mode"]')).toHaveValue("purchase_pack");
    await expect(button).toBeDisabled();
    await page.locator('input[type="radio"]:not([name])').nth(1).check();
    await expect(page.locator('input[name="pulse_mode"]')).toHaveValue("overage");
    await expect(button).toBeEnabled();
    await device.selectOption("candela");
    await expect(billing.nth(0)).toBeChecked();
    await expect(page.locator('input[name="pulse_mode"]')).toHaveValue("none");
    await expect(page.locator('input[name="pulses_used"]')).toHaveCount(0);
    await device.selectOption("deka");
    await button.click();
    await expect.poll(()=>page.evaluate(()=>window.submissions.length)).toBe(1);
    const submitted = await page.evaluate(()=>window.submissions[0]);
    assert.equal(submitted.laser_device_key,"deka");
    assert.equal(submitted.service_id,"face");
    assert.equal(submitted.patient_package_id,"");
    assert.equal(submitted.pulse_mode,"none");
    assert.match(submitted.operation_token,/^[0-9a-f-]{36}$/);
    assert.deepEqual(errors,[]);
    await page.close();
    console.log("Chrome iteration",attempt+1,"PASS");
  }
} finally {
  await browser?.close();
  rmSync(dir,{recursive:true,force:true});
}
