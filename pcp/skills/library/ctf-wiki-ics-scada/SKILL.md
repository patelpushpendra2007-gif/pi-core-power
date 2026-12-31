---
name: ctf-wiki-ics-scada
description: Industrial Control Systems (ICS/OT/SCADA) security and offline protocol analysis guide modeled on ctf-wiki (docs/ics). Covers Purdue model segmentation, Modbus/TCP, S7comm, DNP3, BACnet, OPC UA packet analysis, and OT defensive hardening.
metadata:
  category: CTF
  keywords: "ctf-wiki-ics-scada, ics, scada, ot security, modbus, s7comm, dnp3, bacnet, opc ua, plc, purdue model, industrial protocol, ics ctf, scada forensics"
---

# CTF Wiki — ICS / SCADA & OT Protocol Analysis (`ctf-wiki/docs/ics`)

Defensive OT/ICS analysis workflow modeled on CTF Wiki's `ics` section (`discover`, `learn`, `ctfs`). Strictly for offline PCAPs, simulated ICS labs, and authorized CTF challenges — never touch live industrial or physical infrastructure.

## 1. Architecture & Safety Context
- Always recognize the **Purdue Model** zones (Enterprise IT Level 4–5 → DMZ Level 3.5 → Site Operations Level 3 → Control/PLC Level 1–2 → Physical Process Level 0).
- In offline CTF captures, analyze **read-only PCAP/telemetry files** to reconstruct registers, coils, setpoints, and abnormal command sequences without ever sending packets to real devices.

## 2. Common OT Protocols (Offline Inspection Cues)
| Protocol | Typical Port | Key Fields to Inspect in Wireshark / `tshark` |
| --- | --- | --- |
| **Modbus/TCP** | `502/tcp` | Transaction ID, Unit ID, Function Code (`0x01`–`0x06`, `0x0f`, `0x10`), Register address & values |
| **S7comm (Siemens)** | `102/tcp` | Job/Ack type, Function, DB number, Byte offset, Read/Write payload |
| **DNP3** | `20000/tcp` | Control byte, Function code, Object group/variation, Analog/Binary point values |
| **BACnet/IP** | `47808/udp` | BVLC/NPDU/APDU, Object type & instance, Property ID (Present Value, Description) |
| **OPC UA** | `4840/tcp` | Security mode/policy (check `None` vs `Basic256Sha256`), NodeId, Service calls |
| **EtherNet/IP (CIP)** | `44818/tcp` | Encapsulation command, CIP service code, Class/Instance/Attribute |

## 3. Useful Read-Only `tshark` Commands
```bash
tshark -r capture.pcap -q -z io,phs                       # protocol hierarchy
tshark -r capture.pcap -Y "modbus" -T fields -e frame.number -e ip.src -e ip.dst -e modbus.func_code -e modbus.data
tshark -r capture.pcap -Y "s7comm" -T fields -e frame.number -e s7comm.param.func
```

## 4. Defensive Hardening
- Enforce strict IT/OT segmentation via an Industrial DMZ and allowlisted unidirectional/firewall rules.
- Replace unauthenticated cleartext protocols (`Modbus`, legacy `S7comm`) with authenticated/encrypted alternatives (`OPC UA SignAndEncrypt`, VPN/TLS conduits).
- Maintain baseline asset inventories and passive OT anomaly monitoring.

## Response Format (Match User Language)
1. **Protocol & Zone Summary** — Identified OT protocol(s), endpoints, and role.
2. **Capture / Register Timeline** — Read-only sequence of reads, writes, anomalies, or encoded data.
3. **Safe Parser / `tshark` Command** — Exact offline inspection command or Python parser.
4. **OT Hardening Takeaway** — Segmentation/auth/monitoring recommendation.
