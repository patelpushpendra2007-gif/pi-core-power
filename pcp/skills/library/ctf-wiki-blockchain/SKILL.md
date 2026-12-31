---
name: ctf-wiki-blockchain
description: Smart contract and blockchain security auditing guide modeled on ctf-wiki (docs/blockchain). Covers Ethereum/Solidity EVM concepts, storage layout, reentrancy, access control, delegatecall pitfalls, arithmetic/precision bugs, weak randomness, and secure remediation patterns.
metadata:
  category: CTF
  keywords: "ctf-wiki-blockchain, blockchain ctf, smart contract, solidity, ethereum, evm, reentrancy, delegatecall, tx.origin, msg.sender, storage slot, web3 security, contract audit, defi security, on-chain randomness"
---

# CTF Wiki — Blockchain & Smart Contract Auditing (`ctf-wiki/docs/blockchain`)

Structured smart-contract audit workflow modeled on CTF Wiki's `blockchain` curriculum (`ethereum`, `publicblockchain`, `challenges`). For authorized CTF contracts (Ethernaut/Paradigm-style labs), coursework, and user-provided Solidity/EVM code only.

## 1. Contract & Architecture Review
1. **Compiler & pragma**: Check Solidity version (`<0.8.0` lacks built-in checked arithmetic; `>=0.8.0` reverts on overflow unless inside `unchecked {}`).
2. **State & storage layout**: Map state variables to 32-byte storage slots (`private` visibility only restricts Solidity access — **all on-chain storage is publicly readable**).
3. **Entry points & privileges**: List every `public`/`external` function, `payable` modifier, `fallback`/`receive`, constructor/initializer, and admin modifier (`onlyOwner`).

## 2. Classic Bug-Class Audit Checklist (Detection + Fix)
| Bug Class | What to Look For | Defensive Remediation |
| --- | --- | --- |
| **Reentrancy** | External call (`call{value:}`, token hook) **before** updating balance/state | Checks-Effects-Interactions (CEI) + `ReentrancyGuard` |
| **Access Control** | Missing modifier, `tx.origin` used for auth, unprotected `initialize()` | Use `msg.sender`, OpenZeppelin `Ownable`/RBAC, disable initializers on impls |
| **Arithmetic / Rounding** | Pre-0.8 overflow/underflow, `unchecked {}`, division before multiplication | Solidity `>=0.8.x`, multiply before divide, explicit bounds checks |
| **`delegatecall` / Proxy** | User-controlled target, mismatched storage slot order across proxy & logic | Immutable/allowlisted targets, ERC-1967 storage slots |
| **Weak Randomness** | `block.timestamp`, `blockhash`, `prevrandao` used for secrets/lotteries | Commit-reveal or verifiable randomness (VRF) |
| **Private Data Exposure** | Secrets/passwords stored in `private` state variables or constructor args | Never store secrets on-chain; store hashes/commitments only |
| **External Return / DoS** | Unchecked `send`/`call` return, unbounded loops over user-grown arrays | Check return values, pull-over-push payments, pagination |
| **Signature / Replay** | Missing `nonce`, `chainId`, or domain separator (EIP-712) | Use EIP-712 typed data with nonce + expiry + `ecrecover != address(0)` |

## 3. Response Format (Match User Language)
1. **Contract Summary & Trust Boundaries** — Roles, assets, external calls, compiler version.
2. **Findings by Bug Class** — Exact line/pattern, severity, and why the invariant breaks.
3. **Verification Check** — Safe local unit-test assertion (Foundry/Hardhat test concept, not live-chain abuse).
4. **Hardening Patch** — Clean corrected Solidity snippet.
