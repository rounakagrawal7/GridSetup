import { useCallback, useEffect, useRef, useState } from "react";
import {
  Check,
  Clock,
  MessageSquare,
  Pause,
  Play,
  RefreshCw,
  Send,
  Trash2,
  Webhook,
  X,
} from "lucide-react";
import {
  ApiError,
  createSchedule,
  getGatewayStatus,
  getSchedules,
  scheduleAction,
  sendGatewayMessage,
  updateGatewayChannel,
} from "../api";
import type {
  GatewayStatus,
  ScheduledJob,
  SchedulerStatus,
} from "../types";

type ChannelName =
  | "telegram"
  | "slack"
  | "discord"
  | "webhook"
  | "whatsapp"
  | "signal"
  | "teams"
  | "matrix"
  | "homeassistant"
  | "imessage"
  | "googlechat"
  | "feishu"
  | "line"
  | "sms"
  | "irc";

interface ChannelField {
  key: string;
  label: string;
  secret?: boolean;
  list?: boolean;
  boolean?: boolean;
  placeholder: string;
}

const CHANNEL_LABELS: Record<ChannelName, string> = {
  telegram: "Telegram",
  slack: "Slack",
  discord: "Discord",
  webhook: "Webhook",
  whatsapp: "WhatsApp",
  signal: "Signal",
  teams: "Teams",
  matrix: "Matrix",
  homeassistant: "Home Assistant",
  imessage: "iMessage",
  googlechat: "Google Chat",
  feishu: "Feishu / Lark",
  line: "LINE",
  sms: "SMS",
  irc: "IRC",
};

const CHANNEL_FIELDS: Record<ChannelName, ChannelField[]> = {
  telegram: [
    {
      key: "token",
      label: "Bot token",
      secret: true,
      placeholder: "123456:ABC… from @BotFather",
    },
    {
      key: "allowed_chat_ids",
      label: "Allowed chat IDs",
      list: true,
      placeholder: "123456789, 987654321",
    },
    {
      key: "default_chat_id",
      label: "Default chat ID",
      placeholder: "123456789",
    },
  ],
  slack: [
    {
      key: "webhook_url",
      label: "Incoming webhook URL",
      secret: true,
      placeholder: "https://hooks.slack.com/services/…",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Slack signing secret",
      secret: true,
      placeholder: "Signs X-Slack-Signature callbacks",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
    {
      key: "verification_token",
      label: "Slack verification token",
      secret: true,
      placeholder: "Optional Slack app token",
    },
    {
      key: "allowed_channel_ids",
      label: "Allowed channel IDs",
      list: true,
      placeholder: "C01234567",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed user IDs",
      list: true,
      placeholder: "U01234567",
    },
    {
      key: "default_channel_id",
      label: "Default channel ID",
      placeholder: "C01234567",
    },
  ],
  discord: [
    {
      key: "webhook_url",
      label: "Webhook URL",
      secret: true,
      placeholder: "https://discord.com/api/webhooks/…",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "public_key",
      label: "Discord application public key",
      secret: true,
      placeholder: "Ed25519 public key (hex)",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
    {
      key: "allowed_channel_ids",
      label: "Allowed channel IDs",
      list: true,
      placeholder: "123456789012345678",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed user IDs",
      list: true,
      placeholder: "123456789012345678",
    },
    {
      key: "default_channel_id",
      label: "Default channel ID",
      placeholder: "123456789012345678",
    },
  ],
  webhook: [
    {
      key: "url",
      label: "Outbound webhook URL",
      secret: true,
      placeholder: "https://example.com/grid-hook",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Webhook signing secret (HMAC)",
      secret: true,
      placeholder: "Checks timestamp + X-Grid-Gateway-Signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed sender IDs",
      list: true,
      placeholder: "local",
    },
  ],
  whatsapp: [
    {
      key: "access_token",
      label: "Meta Graph API access token",
      secret: true,
      placeholder: "EAAG… from Meta app",
    },
    {
      key: "phone_number_id",
      label: "Phone number ID",
      placeholder: "123456789012345",
    },
    {
      key: "verify_token",
      label: "Webhook verify token",
      secret: true,
      placeholder: "Meta GET hub.verify_token",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "app_secret",
      label: "Meta app secret",
      secret: true,
      placeholder: "Signs X-Hub-Signature-256 callbacks",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed sender numbers",
      list: true,
      placeholder: "15550001111, 15550002222",
    },
    {
      key: "default_recipient",
      label: "Default recipient number",
      placeholder: "15550001111",
    },
  ],
  signal: [
    {
      key: "api_url",
      label: "signal-cli REST API URL",
      placeholder: "http://127.0.0.1:8080",
    },
    {
      key: "number",
      label: "Registered sender number",
      placeholder: "+15550000000",
    },
    {
      key: "api_token",
      label: "API bearer token",
      secret: true,
      placeholder: "Optional",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Optional timestamped signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed sender numbers",
      list: true,
      placeholder: "+15550001111",
    },
    {
      key: "default_recipient",
      label: "Default recipient number",
      placeholder: "+15550001111",
    },
  ],
  teams: [
    {
      key: "webhook_url",
      label: "Teams workflow webhook URL",
      secret: true,
      placeholder: "https://…webhook.office.com/…",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Optional timestamped signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
    {
      key: "verification_token",
      label: "Inbound verification token",
      secret: true,
      placeholder: "Optional payload token",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed user IDs",
      list: true,
      placeholder: "user-id-1, user-id-2",
    },
    {
      key: "allowed_conversation_ids",
      label: "Allowed conversation IDs",
      list: true,
      placeholder: "conv-1",
    },
    {
      key: "default_conversation_id",
      label: "Default conversation ID",
      placeholder: "conv-1",
    },
  ],
  matrix: [
    {
      key: "homeserver",
      label: "Homeserver URL",
      placeholder: "https://matrix.example.org",
    },
    {
      key: "access_token",
      label: "Matrix access token",
      secret: true,
      placeholder: "syt_…",
    },
    {
      key: "user_id",
      label: "Bot user ID",
      placeholder: "@grid:example.org",
    },
    {
      key: "allowed_room_ids",
      label: "Allowed room IDs",
      list: true,
      placeholder: "!room1:example.org",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed user IDs",
      list: true,
      placeholder: "@you:example.org",
    },
    {
      key: "default_room_id",
      label: "Default room ID",
      placeholder: "!room1:example.org",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "For webhook bridge callbacks",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Optional timestamped signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
  ],
  homeassistant: [
    {
      key: "base_url",
      label: "Home Assistant URL",
      placeholder: "http://homeassistant.local:8123",
    },
    {
      key: "access_token",
      label: "Long-lived access token",
      secret: true,
      placeholder: "Home Assistant profile token",
    },
    {
      key: "notify_service",
      label: "Notify service",
      placeholder: "notify.notify",
    },
    {
      key: "default_title",
      label: "Default notification title",
      placeholder: "Optional title for notifications",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed sender IDs",
      list: true,
      placeholder: "alice, home-assistant",
    },
    {
      key: "allowed_entity_ids",
      label: "Allowed entity IDs",
      list: true,
      placeholder: "automation.front_door, binary_sensor.motion",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Checks timestamp + X-Grid-Gateway-Signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
  ],
  imessage: [
    {
      key: "api_url",
      label: "iMessage bridge URL",
      placeholder: "http://127.0.0.1:1234",
    },
    {
      key: "password",
      label: "Bridge password",
      secret: true,
      placeholder: "BlueBubbles server password",
    },
    {
      key: "default_recipient",
      label: "Default chat GUID or handle",
      placeholder: "iMessage;-;+15551234567 or +15551234567",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed handles / chat GUIDs",
      list: true,
      placeholder: "+15551234567, iMessage;-;+15551234567",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Checks timestamp + X-Grid-Gateway-Signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
  ],
  googlechat: [
    {
      key: "webhook_url",
      label: "Space webhook URL",
      secret: true,
      placeholder: "https://chat.googleapis.com/v1/spaces/.../messages?key=...",
    },
    {
      key: "verification_token",
      label: "Inbound bearer/verification token",
      secret: true,
      placeholder: "Optional Google Chat callback token",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed user IDs / emails",
      list: true,
      placeholder: "users/123456, alice@example.com",
    },
    {
      key: "allowed_space_ids",
      label: "Allowed space IDs",
      list: true,
      placeholder: "spaces/AAAA...",
    },
    {
      key: "default_space_id",
      label: "Default space ID",
      placeholder: "spaces/AAAA...",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Checks timestamp + X-Grid-Gateway-Signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
  ],
  feishu: [
    {
      key: "webhook_url",
      label: "Custom bot webhook URL",
      secret: true,
      placeholder: "https://open.feishu.cn/open-apis/bot/v2/hook/...",
    },
    {
      key: "app_id",
      label: "App ID",
      placeholder: "cli_... (optional app API mode)",
    },
    {
      key: "app_secret",
      label: "App secret",
      secret: true,
      placeholder: "Feishu/Lark app secret",
    },
    {
      key: "verification_token",
      label: "Event verification token",
      secret: true,
      placeholder: "Feishu event subscription token",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed sender open/user IDs",
      list: true,
      placeholder: "ou_xxx, alice@example.com",
    },
    {
      key: "allowed_chat_ids",
      label: "Allowed chat IDs",
      list: true,
      placeholder: "oc_xxx",
    },
    {
      key: "default_chat_id",
      label: "Default chat ID",
      placeholder: "oc_xxx",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Feishu/Lark signing secret",
      secret: true,
      placeholder: "Verifies X-Lark-Signature callbacks",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
  ],
  line: [
    {
      key: "channel_access_token",
      label: "Channel access token",
      secret: true,
      placeholder: "LINE Messaging API token",
    },
    {
      key: "channel_secret",
      label: "Channel secret",
      secret: true,
      placeholder: "Signs X-Line-Signature callbacks",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed LINE user IDs",
      list: true,
      placeholder: "Uxxxxxxxxxxxxxxxx",
    },
    {
      key: "default_recipient",
      label: "Default recipient user/group ID",
      placeholder: "Uxxxxxxxxxxxxxxxx",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Checks timestamp + X-Grid-Gateway-Signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
  ],
  sms: [
    {
      key: "account_sid",
      label: "Twilio account SID",
      placeholder: "AC...",
    },
    {
      key: "auth_token",
      label: "Twilio auth token",
      secret: true,
      placeholder: "Twilio auth token",
    },
    {
      key: "from_number",
      label: "From number",
      placeholder: "+15550000000",
    },
    {
      key: "messaging_service_sid",
      label: "Messaging service SID",
      placeholder: "MG... (optional)",
    },
    {
      key: "public_url",
      label: "Public webhook URL",
      placeholder: "https://grid.example/api/v1/gateway/inbound/sms",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed sender numbers",
      list: true,
      placeholder: "+15551112222",
    },
    {
      key: "default_recipient",
      label: "Default recipient number",
      placeholder: "+15551112222",
    },
    {
      key: "inbound_secret",
      label: "Inbound shared secret",
      secret: true,
      placeholder: "Sent as X-Grid-Gateway-Secret header",
    },
    {
      key: "signing_secret",
      label: "Callback signing secret (HMAC)",
      secret: true,
      placeholder: "Checks timestamp + X-Grid-Gateway-Signature",
    },
    {
      key: "require_signature",
      label: "Require signed callbacks",
      boolean: true,
      placeholder: "",
    },
  ],
  irc: [
    {
      key: "host",
      label: "IRC server",
      placeholder: "irc.libera.chat",
    },
    {
      key: "port",
      label: "Port",
      placeholder: "6697",
    },
    {
      key: "tls",
      label: "Use TLS",
      boolean: true,
      placeholder: "",
    },
    {
      key: "nick",
      label: "Nickname",
      placeholder: "grid",
    },
    {
      key: "username",
      label: "Username",
      placeholder: "grid",
    },
    {
      key: "password",
      label: "Server password",
      secret: true,
      placeholder: "Optional PASS",
    },
    {
      key: "channels",
      label: "Channels to join",
      list: true,
      placeholder: "#grid, #ops",
    },
    {
      key: "allowed_user_ids",
      label: "Allowed nicknames",
      list: true,
      placeholder: "alice, bob",
    },
    {
      key: "default_channel",
      label: "Default channel",
      placeholder: "#grid",
    },
  ],
};

function formatNext(job: ScheduledJob): string {
  const timestamp = Number(job.next_run || 0);
  if (!timestamp) return "—";
  const date = new Date(timestamp * 1000);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function jobState(job: ScheduledJob): "done" | "paused" | "active" {
  if (job.completed) return "done";
  return job.enabled ? "active" : "paused";
}

export function MessagingCard({ onAuthLost }: { onAuthLost: () => void }) {
  const [gateway, setGateway] = useState<GatewayStatus | null>(null);
  const [channel, setChannel] = useState<ChannelName>("telegram");
  const [form, setForm] = useState<Record<string, string>>({});
  const [channelEnabled, setChannelEnabled] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loadingGateway, setLoadingGateway] = useState(true);

  const [schedules, setSchedules] = useState<ScheduledJob[]>([]);
  const [schedulerStatus, setSchedulerStatus] = useState<SchedulerStatus | null>(
    null,
  );
  const [sendChannels, setSendChannels] = useState<string[]>([]);
  const [loadingSchedules, setLoadingSchedules] = useState(true);
  const [prompt, setPrompt] = useState("");
  const [when, setWhen] = useState("");
  const [scheduleChannel, setScheduleChannel] = useState("local");
  const [recipient, setRecipient] = useState("");
  const [scheduleBusy, setScheduleBusy] = useState("");

  const [testChannel, setTestChannel] = useState("");
  const [testText, setTestText] = useState("");
  const channelRef = useRef<ChannelName>("telegram");
  channelRef.current = channel;

  const handleFailure = useCallback(
    (exc: unknown, prefix: string) => {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`${prefix}: ${exc instanceof Error ? exc.message : "request failed"}`);
    },
    [onAuthLost],
  );

  const loadGateway = useCallback(async () => {
    try {
      const result = await getGatewayStatus();
      setGateway(result);
      const currentInfo = result.channels?.[channelRef.current];
      setChannelEnabled(
        currentInfo?.configured ? currentInfo.enabled : true,
      );
      setSendChannels(result.send_channels || []);
      setTestChannel((current) =>
        current && (result.send_channels || []).includes(current)
          ? current
          : (result.send_channels || [])[0] || "",
      );
      setScheduleChannel((current) =>
        current === "local" || (result.send_channels || []).includes(current)
          ? current
          : "local",
      );
    } catch (exc) {
      handleFailure(exc, "Could not load messaging gateway");
    } finally {
      setLoadingGateway(false);
    }
  }, [handleFailure]);

  const loadSchedules = useCallback(async () => {
    try {
      const result = await getSchedules();
      setSchedules(result.schedules || []);
      setSchedulerStatus(result.status || null);
      setSendChannels(result.send_channels || []);
    } catch (exc) {
      handleFailure(exc, "Could not load scheduled prompts");
    } finally {
      setLoadingSchedules(false);
    }
  }, [handleFailure]);

  useEffect(() => {
    void loadGateway();
    void loadSchedules();
  }, [loadGateway, loadSchedules]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 6000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  function selectChannel(next: ChannelName) {
    setChannel(next);
    const info = gateway?.channels?.[next];
    setChannelEnabled(info?.configured ? info.enabled : true);
    const initial: Record<string, string> = {};
    for (const field of CHANNEL_FIELDS[next]) {
      if (!field.boolean) continue;
      initial[field.key] =
        info?.configured && info?.details
          ? info.details[field.key]
            ? "true"
            : "false"
          : "true";
    }
    setForm(initial);
  }

  async function saveChannel() {
    if (busy) return;
    setBusy("channel");
    setError("");
    setNotice("");
    const payload: Record<string, unknown> = { enabled: channelEnabled };
    for (const field of CHANNEL_FIELDS[channel]) {
      const rawValue = (form[field.key] || "").trim();
      if (!rawValue) continue;
      payload[field.key] = field.list
        ? rawValue
            .split(",")
            .map((item) => item.trim())
            .filter(Boolean)
        : rawValue;
    }
    try {
      const result = await updateGatewayChannel(channel, payload);
      setGateway(result);
      setForm({});
      setNotice(result.message || `Saved ${CHANNEL_LABELS[channel]} settings.`);
      await loadSchedules();
    } catch (exc) {
      handleFailure(exc, `Could not save ${CHANNEL_LABELS[channel]} settings`);
    } finally {
      setBusy("");
    }
  }

  async function sendTest() {
    if (busy || !testChannel || !testText.trim()) return;
    setBusy("send");
    setError("");
    setNotice("");
    try {
      const result = await sendGatewayMessage({
        channel: testChannel,
        text: testText.trim(),
      });
      setNotice(result.message || `Sent via ${result.channel}.`);
      setTestText("");
    } catch (exc) {
      handleFailure(exc, "Gateway send failed");
    } finally {
      setBusy("");
    }
  }

  async function addSchedule() {
    if (scheduleBusy) return;
    setScheduleBusy("add");
    setError("");
    setNotice("");
    try {
      const result = await createSchedule({
        prompt: prompt.trim(),
        when: when.trim(),
        channel: scheduleChannel,
        recipient: recipient.trim(),
      });
      setSchedules((previous) => [result.schedule, ...previous]);
      if (result.status) setSchedulerStatus(result.status);
      setNotice(result.message || `Scheduled ${result.schedule.id}.`);
      setPrompt("");
      setWhen("");
    } catch (exc) {
      handleFailure(exc, "Could not schedule prompt");
    } finally {
      setScheduleBusy("");
    }
  }

  async function actOnSchedule(
    id: string,
    action: "pause" | "resume" | "run" | "remove",
  ) {
    if (scheduleBusy) return;
    setScheduleBusy(`${action}:${id}`);
    setError("");
    try {
      const result = await scheduleAction(id, action, action === "run");
      if (action === "remove") {
        setSchedules((previous) => previous.filter((job) => job.id !== id));
        setNotice(`Removed schedule ${id}.`);
      } else if (result.schedule) {
        setSchedules((previous) =>
          previous.map((job) => (job.id === id ? result.schedule! : job)),
        );
        if (action === "run") {
          setNotice(
            result.error
              ? `Schedule ${id} failed: ${result.error}`
              : `Schedule ${id} completed.`,
          );
          if (result.error) setError(result.error);
        } else {
          setNotice(
            `Schedule ${id} ${action === "pause" ? "paused" : "resumed"}.`,
          );
        }
      }
      if (result.status) setSchedulerStatus(result.status);
    } catch (exc) {
      handleFailure(exc, `Could not ${action} schedule`);
    } finally {
      setScheduleBusy("");
    }
  }

  const channelInfo = gateway?.channels?.[channel];
  const selectedFields = CHANNEL_FIELDS[channel];
  const channels = Object.keys(CHANNEL_LABELS) as ChannelName[];

  return (
    <>
      <section className="settings-card messaging-card" aria-label="Messaging gateway and schedules">
        <header className="settings-card-head">
          <div>
            <span className="eyebrow">
              <MessageSquare size={13} /> MESSAGING GATEWAY // SCHEDULED DELIVERY
            </span>
            <h2>Reach GRID from chat</h2>
          </div>
          <span
            className={`settings-chip ${
              sendChannels.length ? "ok" : ""
            }`}
          >
            {sendChannels.length
              ? `${sendChannels.length} CHANNEL${sendChannels.length === 1 ? "" : "S" } READY`
              : "LOCAL SCHEDULES"}
          </span>
        </header>
        <p className="settings-help">
          Connect Telegram, Slack, Discord, WhatsApp, Signal, Microsoft Teams,
          Matrix, Home Assistant, iMessage, Google Chat, Feishu/Lark, LINE, SMS
          or IRC (plus a generic webhook).
          Secrets are write-only from this screen and never shown back. Inbound
          callbacks post to{" "}
          <code>/api/v1/gateway/inbound/&lt;channel&gt;</code>. Configure the
          channel signature secret (Slack signing secret, Discord public key,
          WhatsApp app secret, or timestamped HMAC signing secret) and leave{" "}
          <strong>Require signed callbacks</strong> on for public endpoints;
          legacy <code>X-Grid-Gateway-Secret</code> headers remain for private
          integrations when signature checks are disabled. Telegram and Matrix
          poll directly; voice notes are transcribed locally when host STT is
          installed.
        </p>

        {error ? (
          <div className="workspace-alert error" role="alert">
            <X size={15} />
            <div>
              <strong>Messaging action failed</strong>
              <span>{error}</span>
            </div>
            <button
              type="button"
              className="icon-btn small"
              onClick={() => setError("")}
              aria-label="Dismiss messaging error"
            >
              <X size={12} />
            </button>
          </div>
        ) : null}
        {notice ? (
          <div className="workspace-alert success">
            <Check size={15} />
            <div>
              <span>{notice}</span>
            </div>
            <button
              type="button"
              className="icon-btn small"
              onClick={() => setNotice("")}
              aria-label="Dismiss messaging notice"
            >
              <X size={12} />
            </button>
          </div>
        ) : null}

        <div className="gateway-channel-grid">
          {channels.map((name) => {
            const info = gateway?.channels?.[name];
            return (
              <button
                key={name}
                type="button"
                className={`gateway-channel-row ${
                  channel === name ? "active" : ""
                }`}
                onClick={() => selectChannel(name)}
                data-channel={name}
              >
                <strong>{CHANNEL_LABELS[name]}</strong>
                <span className="gateway-channel-chips">
                  <em className={info?.enabled ? "on" : ""}>
                    {info?.enabled ? "ENABLED" : "OFF"}
                  </em>
                  <em className={info?.can_send ? "on" : ""}>
                    {info?.can_send ? "SEND" : "NO SEND"}
                  </em>
                  <em className={info?.can_receive ? "on" : ""}>
                    {info?.can_receive ? "RECEIVE" : "NO RECEIVE"}
                  </em>
                </span>
              </button>
            );
          })}
        </div>

        <form
          className="gateway-channel-form"
          onSubmit={(event) => {
            event.preventDefault();
            void saveChannel();
          }}
        >
          <div className="gateway-form-head">
            <div>
              <strong>{CHANNEL_LABELS[channel]} settings</strong>
              <span className="mono">
                {channelInfo?.configured ? "configured" : "not configured"}
                {channelInfo?.enabled ? " · enabled" : " · disabled"}
              </span>
            </div>
            <button
              type="button"
              className="ghost-btn tiny"
              onClick={() => void loadGateway()}
              disabled={loadingGateway}
            >
              <RefreshCw size={11} className={loadingGateway ? "spin" : ""} />
              Refresh status
            </button>
          </div>
          <div className="gateway-field-grid">
            {selectedFields.map((field) =>
              field.boolean ? (
                <label
                  key={field.key}
                  className="gateway-field gateway-enabled-toggle"
                >
                  <input
                    type="checkbox"
                    className="gateway-enabled-checkbox"
                    name={`gateway-${channel}-${field.key}`}
                    checked={(form[field.key] || "false") === "true"}
                    onChange={(event) =>
                      setForm((previous) => ({
                        ...previous,
                        [field.key]: event.target.checked ? "true" : "false",
                      }))
                    }
                  />
                  <span>{field.label}</span>
                </label>
              ) : (
                <label key={field.key} className="gateway-field">
                  <span>{field.label}</span>
                  <input
                    className="text-input"
                    name={`gateway-${channel}-${field.key}`}
                    type={field.secret ? "password" : "text"}
                    autoComplete="off"
                    spellCheck={false}
                    placeholder={
                      channelInfo?.configured
                        ? "Leave blank to keep current"
                        : field.placeholder
                    }
                    value={form[field.key] || ""}
                    onChange={(event) =>
                      setForm((previous) => ({
                        ...previous,
                        [field.key]: event.target.value,
                      }))
                    }
                  />
                </label>
              ),
            )}
          </div>
          <div className="gateway-form-actions">
            <label className="gateway-enabled-toggle">
              <input
                type="checkbox"
                className="gateway-enabled-checkbox"
                checked={channelEnabled}
                onChange={(event) => setChannelEnabled(event.target.checked)}
              />
              <span>Enable this channel</span>
            </label>
            <button
              type="submit"
              className="primary-btn small gateway-save-btn"
              disabled={busy === "channel"}
            >
              {busy === "channel" ? "Saving…" : `Save ${CHANNEL_LABELS[channel]}`}
            </button>
          </div>
        </form>

        <div className="gateway-test-row">
          <span className="gateway-test-label">
            <Webhook size={13} /> Send a test
          </span>
          <select
            className="select-input gateway-test-channel"
            value={testChannel}
            onChange={(event) => setTestChannel(event.target.value)}
            disabled={!sendChannels.length}
          >
            {sendChannels.length ? (
              sendChannels.map((name) => (
                <option key={name} value={name}>
                  {CHANNEL_LABELS[name as ChannelName] || name}
                </option>
              ))
            ) : (
              <option value="">No send-capable channels</option>
            )}
          </select>
          <input
            className="text-input gateway-test-text"
            placeholder="Test message from GRID"
            value={testText}
            onChange={(event) => setTestText(event.target.value)}
          />
          <button
            type="button"
            className="ghost-btn small gateway-test-send-btn"
            onClick={() => void sendTest()}
            disabled={busy === "send" || !testChannel || !testText.trim()}
          >
            <Send size={12} />
            {busy === "send" ? "Sending…" : "Send test message"}
          </button>
        </div>
      </section>

      <section className="settings-card schedules-card" aria-label="Scheduled prompts">
        <header className="settings-card-head">
          <div>
            <span className="eyebrow">
              <Clock size={13} /> SCHEDULED DELIVERY // HOST TIMER
            </span>
            <h2>Scheduled prompts</h2>
          </div>
          <span
            className={`settings-chip ${
              schedulerStatus?.running ? "ok" : ""
            }`}
          >
            {schedulerStatus?.enabled ?? 0} ACTIVE
          </span>
        </header>
        <p className="settings-help">
          Run a prompt on a schedule and deliver the reply through a configured
          channel (or keep it local). Friendly times: <code>in 10m</code>,{" "}
          <code>2026-12-18 09:00</code>, <code>daily 09:00</code>,{" "}
          <code>weekly monday 09:00</code>, <code>every 2h</code>.
        </p>

        <form
          className="schedule-form"
          onSubmit={(event) => {
            event.preventDefault();
            void addSchedule();
          }}
        >
          <input
            className="text-input schedule-prompt-input"
            placeholder="What should GRID do? e.g. Give me a morning brief"
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
          />
          <div className="schedule-form-row">
            <input
              className="text-input schedule-when-input"
              placeholder="When: in 10m · daily 09:00 · weekly monday 09:00"
              value={when}
              onChange={(event) => setWhen(event.target.value)}
            />
            <select
              className="select-input schedule-channel-select"
              value={scheduleChannel}
              onChange={(event) => setScheduleChannel(event.target.value)}
              aria-label="Delivery channel"
            >
              <option value="local">Local only (no message)</option>
              {sendChannels.map((name) => (
                <option key={name} value={name}>
                  {CHANNEL_LABELS[name as ChannelName] || name}
                </option>
              ))}
            </select>
            <input
              className="text-input schedule-recipient-input"
              placeholder="Recipient (optional)"
              value={recipient}
              onChange={(event) => setRecipient(event.target.value)}
              disabled={scheduleChannel === "local"}
            />
            <button
              type="submit"
              className="primary-btn small schedule-add-btn"
              disabled={
                scheduleBusy === "add" || !prompt.trim() || !when.trim()
              }
            >
              <Clock size={12} />
              {scheduleBusy === "add" ? "Scheduling…" : "Schedule prompt"}
            </button>
          </div>
        </form>

        {loadingSchedules ? (
          <div className="workspace-empty compact">Reading schedules…</div>
        ) : schedules.length === 0 ? (
          <div className="workspace-empty compact">
            No scheduled prompts yet. Add one above or run{" "}
            <code>/schedule add in 10m | Check the weather</code> from chat.
          </div>
        ) : (
          <div className="schedule-list">
            {schedules.map((job) => {
              const state = jobState(job);
              const busyJob = scheduleBusy.endsWith(`:${job.id}`);
              return (
                <div
                  className={`schedule-row state-${state}`}
                  key={job.id}
                  data-schedule-id={job.id}
                >
                  <div className="schedule-row-main">
                    <div className="schedule-row-head">
                      <span className={`schedule-state ${state}`}>
                        {state}
                      </span>
                      <strong>{job.prompt}</strong>
                    </div>
                    <div className="schedule-row-meta mono">
                      <span>{job.label}</span>
                      <span>next {formatNext(job)}</span>
                      <span>
                        via {job.channel}
                        {job.recipient ? `:${job.recipient}` : ""}
                      </span>
                      <span>runs {job.runs}</span>
                    </div>
                    {job.last_error ? (
                      <div className="schedule-result error">
                        Last error: {job.last_error}
                      </div>
                    ) : job.last_result ? (
                      <div className="schedule-result">
                        Last reply:{" "}
                        {job.last_result.replace(/\s+/g, " ").slice(0, 180)}
                        {job.last_result.length > 180 ? "…" : ""}
                      </div>
                    ) : null}
                  </div>
                  <div className="schedule-row-actions">
                    <button
                      type="button"
                      className="ghost-btn tiny schedule-run-btn"
                      onClick={() => void actOnSchedule(job.id, "run")}
                      disabled={busyJob}
                      title="Run this prompt now"
                    >
                      <Play size={11} /> Run now
                    </button>
                    {state === "active" ? (
                      <button
                        type="button"
                        className="ghost-btn tiny schedule-pause-btn"
                        onClick={() => void actOnSchedule(job.id, "pause")}
                        disabled={busyJob}
                      >
                        <Pause size={11} /> Pause
                      </button>
                    ) : state === "paused" ? (
                      <button
                        type="button"
                        className="ghost-btn tiny schedule-resume-btn"
                        onClick={() => void actOnSchedule(job.id, "resume")}
                        disabled={busyJob}
                      >
                        <Play size={11} /> Resume
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="ghost-btn tiny danger schedule-remove-btn"
                      onClick={() => void actOnSchedule(job.id, "remove")}
                      disabled={busyJob}
                      title="Remove schedule"
                    >
                      <Trash2 size={11} /> Remove
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </>
  );
}
