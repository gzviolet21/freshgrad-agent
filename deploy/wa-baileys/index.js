import makeWASocket, {
  Browsers,
  DisconnectReason,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
  fetchLatestWaWebVersion,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";
import qrcode from "qrcode-terminal";

const BACKEND_URL = (process.env.BACKEND_URL || "http://sharelok-app:8000").replace(/\/+$/, "");
const BRIDGE_SECRET = (process.env.WA_BRIDGE_SECRET || "").trim();
const AUTH_DIR = process.env.WA_AUTH_DIR || "/auth";
const PAIRING_PHONE = (process.env.WA_PAIRING_PHONE || "").replace(/\D+/g, "");
const MAX_MEDIA_BYTES = 5 * 1024 * 1024;

if (!BRIDGE_SECRET) {
  console.error("FATAL: WA_BRIDGE_SECRET is not set in environment.");
  process.exit(1);
}

const logger = pino({ level: process.env.LOG_LEVEL || "warn" });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function extractText(message) {
  if (!message) return "";
  return (
    message.conversation ||
    message.extendedTextMessage?.text ||
    message.imageMessage?.caption ||
    message.documentMessage?.caption ||
    ""
  ).trim();
}

async function resolveWaVersion() {
  try {
    const waWeb = await fetchLatestWaWebVersion();
    if (waWeb?.version && waWeb.isLatest !== false) {
      console.log(`Using live WA Web version: ${waWeb.version.join(".")}`);
      return waWeb.version;
    }
    if (waWeb?.version) {
      console.log(`Using WA Web fallback version: ${waWeb.version.join(".")}`);
      return waWeb.version;
    }
  } catch (err) {
    console.warn("fetchLatestWaWebVersion failed, trying Baileys version:", err?.message || err);
  }
  const baileys = await fetchLatestBaileysVersion();
  console.log(`Using Baileys default WA version: ${baileys.version.join(".")}`);
  return baileys.version;
}

async function startSocket() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const version = await resolveWaVersion();

  const sock = makeWASocket({
    version,
    auth: state,
    logger,
    browser: Browsers.ubuntu("Chrome"),
    markOnlineOnConnect: false,
  });

  if (PAIRING_PHONE && !state.creds.registered) {
    setTimeout(async () => {
      try {
        const code = await sock.requestPairingCode(PAIRING_PHONE);
        console.log(`\n=== WhatsApp Pairing Code for ${PAIRING_PHONE}: ${code} ===\n`);
      } catch (err) {
        console.warn("Failed requesting pairing code:", err?.message || err);
      }
    }, 3000);
  }

  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", async (update) => {
    const { connection, lastDisconnect, qr } = update;
    if (qr) {
      console.log("\n=== Scan this QR code in WhatsApp -> Linked Devices ===");
      qrcode.generate(qr, { small: true });
      console.log("======================================================\n");
    }
    if (connection === "open") {
      console.log("ShareLok WhatsApp Baileys bridge connected!");
    }
    if (connection === "close") {
      const code = lastDisconnect?.error?.output?.statusCode;
      if (code === DisconnectReason.loggedOut) {
        console.error("WhatsApp logged out. Remove the wa_auth volume and restart to scan a fresh QR code.");
        process.exit(1);
      }
      console.warn(`WhatsApp disconnected (code=${code ?? "unknown"}), reconnecting in 5s...`);
      await sleep(5000);
      startSocket();
    }
  });

  sock.ev.on("messages.upsert", async ({ messages, type }) => {
    if (type !== "notify") return;
    for (const msg of messages) {
      try {
        if (!msg.message || msg.key.fromMe) continue;
        const jid = msg.key.remoteJid || "";
        if (!jid || jid === "status@broadcast" || jid.endsWith("@g.us")) continue;

        const sender = jid.split("@")[0].split(":")[0];
        const senderName = msg.pushName || "";
        const messageId = msg.key.id || "";
        const text = extractText(msg.message);

        let mediaFilename = "";
        let mediaMime = "";
        let mediaBase64 = "";

        const docMsg = msg.message.documentMessage || msg.message.documentWithCaptionMessage?.message?.documentMessage;
        const imgMsg = msg.message.imageMessage;
        if (docMsg || imgMsg) {
          mediaMime = (docMsg?.mimetype || imgMsg?.mimetype || "").split(";")[0].trim();
          mediaFilename = docMsg?.fileName || (imgMsg ? "cv_photo.jpg" : "cv_upload.pdf");
          const fileLen = Number(docMsg?.fileLength || imgMsg?.fileLength || 0);
          if (fileLen > MAX_MEDIA_BYTES) {
            await sock.sendMessage(jid, { text: "File CV terlalu besar (maksimal 5 MB) 😅 Kirim file yang lebih kecil ya." });
            continue;
          }
          const buffer = await downloadMediaMessage(msg, "buffer", {}, { logger, reuploadRequest: sock.updateMediaMessage });
          if (buffer.length > MAX_MEDIA_BYTES) {
            await sock.sendMessage(jid, { text: "File CV terlalu besar (maksimal 5 MB) 😅 Kirim file yang lebih kecil ya." });
            continue;
          }
          mediaBase64 = buffer.toString("base64");
        } else if (!text) {
          continue;
        }

        await sock.sendPresenceUpdate("composing", jid).catch(() => {});

        const resp = await fetch(`${BACKEND_URL}/internal/whatsapp/baileys`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Bridge-Secret": BRIDGE_SECRET,
          },
          body: JSON.stringify({
            message_id: messageId,
            sender,
            sender_name: senderName,
            text,
            media_filename: mediaFilename,
            media_mime: mediaMime,
            media_base64: mediaBase64,
          }),
        });

        if (!resp.ok) {
          const errText = await resp.text().catch(() => "");
          console.error(`Backend bridge error HTTP ${resp.status}: ${errText.slice(0, 200)}`);
          continue;
        }

        const data = await resp.json();
        const replies = Array.isArray(data.replies) ? data.replies : [];
        for (const replyText of replies) {
          if (!replyText) continue;
          await sleep(450);
          await sock.sendMessage(jid, { text: replyText });
        }
        await sock.sendPresenceUpdate("paused", jid).catch(() => {});
      } catch (err) {
        console.error("Failed processing WA message:", err?.message || err);
      }
    }
  });
}

startSocket().catch((err) => {
  console.error("Fatal Baileys startup error:", err);
  process.exit(1);
});
