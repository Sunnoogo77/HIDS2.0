import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { coveredBy, explain, suggestion } from "./catalog.js";
import { csv, dayKey, modeWarning } from "./format.js";
import { SCENARIOS, played } from "./scenarios.js";
import { differingBits, sha256 } from "./sha256.js";

test("sha256 donne le même résultat que Node, à toutes les longueurs de bloc", () => {
  for (let n = 0; n < 200; n++) {
    const text = "é€x\n".repeat(n).slice(0, n);
    assert.equal(sha256(text), createHash("sha256").update(text).digest("hex"));
  }
  assert.equal(differingBits("0f", "ff"), 4);
});

test("un dossier couvre son contenu, un fichier isolé ne couvre pas un dossier", () => {
  const entry = { pattern: "/usr/bin*" };
  assert.equal(coveredBy(entry, [{ kind: "file", path: "/usr/bin/find" }]), undefined);
  assert.ok(coveredBy(entry, [{ kind: "folder", path: "/usr" }]));
  assert.ok(coveredBy({ pattern: "/etc/passwd" }, [{ kind: "folder", path: "/etc" }]));
  assert.equal(coveredBy({ pattern: "/etc/passwd" }, [{ kind: "folder", path: "/etc/pass" }]), undefined);
  assert.ok(coveredBy({ pattern: "*/.bashrc" }, [{ kind: "file", path: "/home/alice/.bashrc" }]));
});

test("le catalogue explique fichiers et dossiers", () => {
  const catalog = [{ pattern: "/etc/ssh/*", title: "SSH" }];
  assert.equal(explain(catalog, "/etc/ssh/sshd_config").title, "SSH");
  assert.equal(explain(catalog, "/etc/ssh").title, "SSH");
  assert.equal(explain(catalog, "/etc/sshx"), undefined);
  assert.deepEqual(suggestion(catalog[0]), { kind: "folder", path: "/etc/ssh" });
});

test("les droits dangereux sont signalés, pas les autres", () => {
  assert.match(modeWarning("0755", "4755"), /Setuid/);
  assert.match(modeWarning("0644", "0666"), /écrire/);
  assert.equal(modeWarning("0644", "0600"), null);
});

test("un nom de fichier ne devient pas une formule dans le CSV", () => {
  assert.ok(csv([["=cmd()", 'a"b']]).includes(`"'=cmd()";"a""b"`));
});

test("dayKey suit le fuseau local", () => {
  assert.equal(dayKey(new Date(2026, 0, 5, 0, 30)), "2026-01-05");
});

test("chaque attaque change le fichier ou ses droits", () => {
  for (const s of SCENARIOS) assert.ok(s.attack.mode || played(s).some((l) => l.sign === "+"), s.id);
});
