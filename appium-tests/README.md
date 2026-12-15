# SCOS Android Appium E2E Test Suite

End-to-end Appium (UiAutomator2 + WebView) test suite for the SCOS Capacitor Android app (`com.scos.app`).

## Prerequisites for Live Execution
1. Appium 2.x server running with `uiautomator2` driver installed:
   ```bash
   npm install -g appium
   appium driver install uiautomator2
   appium --address 127.0.0.1 --port 4723 --allow-insecure chromedriver_autodownload
   ```
2. Android Emulator or physical Android device connected via `adb devices`.
3. Debug APK built at `mobile/android/app/build/outputs/apk/debug/app-debug.apk`.
4. Install Node dependencies in this folder (`npm install`) or use shared `exceljs`.

## Run
- Live Appium execution + Excel report:
  ```bash
  node tests/app-e2e-tests.js
  ```
- Export 312-case test matrix Excel report without an attached device (`NOT EXECUTED` baseline):
  ```bash
  node tests/app-e2e-tests.js --export-matrix
  ```

Report output: `../test-reports/scos_appium_e2e_report.xlsx`
