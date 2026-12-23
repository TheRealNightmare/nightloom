// After `tsc -p tsconfig.build.json` (into dist/): copy the static files and
// write the manifest's version from package.json. Browsers take only numbers
// (X.Y.Z); a release candidate's full version goes in version_name.
import { cpSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const dist = join(root, "dist");
const { version } = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));

cpSync(join(root, "static"), dist, { recursive: true });
const manifest = JSON.parse(readFileSync(join(root, "static", "manifest.json"), "utf8"));
manifest.version = version.replace(/-.*$/, "");
if (manifest.version !== version) manifest.version_name = version;
writeFileSync(join(dist, "manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);
console.log(`Built the extension ${version} into dist/`);
