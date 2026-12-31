---
name: ctf-wiki-android
description: Android APK, DEX, Smali, Manifest, JNI, and runtime security analysis guide modeled on ctf-wiki (docs/android). Covers static APK triage, jadx/apktool workflows, AndroidManifest permissions/exported components, native .so inspection, and defensive mobile hardening.
metadata:
  category: CTF
  keywords: "ctf-wiki-android, android ctf, apk analysis, dex, smali, jadx, apktool, androidmanifest, exported activity, jni, libnative, dalvik, art, mobile security, frida concepts"
---

# CTF Wiki — Android Security & APK Analysis (`ctf-wiki/docs/android`)

Defensive mobile analysis workflow modeled on CTF Wiki's `android` curriculum (`basic_develop`, `basic_operating_mechanism`, `basic_reverse`). For authorized APK samples, coursework, and CTF challenges only.

## 1. APK Anatomy & Static Triage (Read-Only)
1. **Unzip / inspect structure** (`unzip -l app.apk` or `apktool d app.apk`):
   - `AndroidManifest.xml` — package name, `minSdk`/`targetSdk`, permissions, `android:debuggable`, `android:allowBackup`, exported `activity`/`service`/`receiver`/`provider`.
   - `classes*.dex` — Dalvik bytecode (`jadx-gui` / `d2j-dex2jar` to inspect decompiled Java/Kotlin, `baksmali` for Smali).
   - `res/` & `assets/` — hardcoded config, strings (`res/values/strings.xml`), bundled DBs, certs, or hidden payloads.
   - `lib/<abi>/*.so` — native C/C++ libraries invoked via JNI (`Java_<pkg>_<class>_<method>`).
   - `META-INF/` — signing certificates and checksums.
2. **Check quick signals first**:
   - Search `strings.xml`, `BuildConfig`, and decompiled source for flags, URLs, keys, SQL queries, `SharedPreferences`, and WebView settings (`setJavaScriptEnabled`, `addJavascriptInterface`).
   - Trace `MainActivity.onCreate()` → input handler → check/crypto routine → JNI boundary if native.

## 2. Dalvik / Smali & JNI Concepts
- **Smali quick cues**: `const-string` (literals), `invoke-virtual` / `invoke-static` (calls), `if-eq` / `if-nez` (branches), `return-*` (outputs).
- **Native JNI check**: Match `System.loadLibrary("foo")` to `lib/*/libfoo.so`, locate `JNI_OnLoad` or `Java_*` exports, and analyze statically (`readelf`, `strings`, disassembler).
- **Obfuscation awareness**: ProGuard/R8 renames identifiers; focus on Android API calls, string builders, and crypto/encoding constants instead of class names.

## 3. Hardening & Remediation Checklist
- Set `android:exported="false"` unless explicitly required; protect exported components with permissions.
- Disable `debuggable` and review `allowBackup` / `network_security_config.xml` (enforce TLS, avoid cleartext HTTP).
- Never embed secrets/API keys directly in APK resources or native binaries.
- Validate WebView origins and avoid exposing broad JS bridges.

## Response Format (Match User Language)
1. **APK Component Summary** — Manifest findings, ABI/native libs, entry activity.
2. **Logic & Data-Flow Trace** — Exact Java/Smali/JNI flow and what is confirmed vs inferred.
3. **Safe Read-Only Commands / Verification Script** (`apktool`, `jadx`, `unzip`, `strings`, `readelf`).
4. **Hardening Takeaway** — Minimal mobile security fix.
