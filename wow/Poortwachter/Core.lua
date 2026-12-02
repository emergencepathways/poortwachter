-- Poortwachter for World of Warcraft: your play time from Poortwachter, inside the game.
--
-- How it works (and why it's safe): Poortwachter writes Data.lua into this folder; the game reads it when the UI
-- loads. Requests for more time go into this addon's SavedVariables, which the game saves when you click Refresh
-- (a normal /reload). Poortwachter reads them, adds the time from your reserve under its usual rules and writes the
-- outcome back. The addon only uses the normal addon API: it never reloads by itself, never in combat, and never
-- does anything for you in the game.
--
-- The countdown can only ever show LESS time than you have: it counts down from when Poortwachter last wrote the
-- file, also while the game was closed (Poortwachter only counts while Steam is open).

local ADDON = ...
local D = PoortwachterData
local DB

local EXTEND_CHOICES = { 15, 30, 60 }
local REQUEST_MAX_AGE = 15 * 60
local ORANGE, RED, GREEN, GREY = "|cffffb000", "|cffff4040", "|cff40ff70", "|cff9d9d9d"

local function say(msg)
  DEFAULT_CHAT_FRAME:AddMessage("|cff6fb7ffPoortwachter|r: " .. msg)
end

-- ------------------------------------------------------------------ the numbers

local function valid()
  return type(D) == "table" and D.format == 1 and type(D.generated) == "number"
end

-- Seconds left right now, never more than Poortwachter allows: time since the file was written is always taken off,
-- and nothing goes past the 02:00 reset. Returns nil without (current) data.
local function secondsLeft()
  if not valid() then return nil end
  local t = time()
  if D.day_ends and t >= D.day_ends then return nil end
  local elapsed = math.max(0, t - D.generated)
  local left
  if D.mode == "play" then
    left = (D.seconds_left or 0) - elapsed
  elseif D.mode == "open" then
    left = (D.day_ends or t) - t
  else
    return 0
  end
  if D.day_ends then left = math.min(left, D.day_ends - t) end
  return math.max(0, math.floor(left))
end

local function clock(s)
  if s >= 3600 then
    return string.format("%d:%02d:%02d", math.floor(s / 3600), math.floor(s % 3600 / 60), s % 60)
  end
  return string.format("%d:%02d", math.floor(s / 60), s % 60)
end

local function minutesText(m)
  m = math.floor(m * 10 + 0.5) / 10
  if m == math.floor(m) then return string.format("%d min", m) end
  return string.format("%.1f min", m)
end

-- Reserve minutes per minute added: 1 until the hour's first minute has been played, double after that.
local function costPer()
  if not valid() or D.mode ~= "play" then return nil end
  local double = D.double_cost or 2
  if (D.extend_cost or double) == 1 and (D.used or 0) + math.max(0, time() - D.generated) < 60 then
    return 1
  end
  return double
end

local function pending()
  local out = {}
  for _, r in ipairs(DB.requests) do
    if not (valid() and D.handled and D.handled[r.id]) then table.insert(out, r) end
  end
  return out
end

local function reserveLeft()
  if not valid() or not D.reserve then return 0 end
  local r = D.reserve
  for _, p in ipairs(pending()) do r = r - (p.cost or 0) end
  return math.max(0, r)
end

-- ------------------------------------------------------------------ requests

-- Outcomes Poortwachter wrote back: say them once, then forget the request. Requests Poortwachter will never apply
-- (from another day, or older than 15 minutes) are dropped too.
local function settleRequests()
  local keep = {}
  local today = valid() and D.day
  for _, r in ipairs(DB.requests) do
    local h = valid() and D.handled and D.handled[r.id]
    if h then
      say((h.ok and GREEN or RED) .. (h.msg or (h.ok and "Time added." or "Not added.")) .. "|r")
    elseif r.day ~= today or time() - (r.created or 0) > REQUEST_MAX_AGE then
      say(RED .. "Your request for +" .. (r.minutes or "?") .. " min wasn't sent in time and was dropped.|r")
    else
      table.insert(keep, r)
    end
  end
  DB.requests = keep
end

local frame, menu

local function reloadNow()
  if InCombatLockdown() then
    say(ORANGE .. "Not during combat. Click Refresh when the fight is over.|r")
    return
  end
  ReloadUI()
end

local function request(minutes)
  local per = costPer()
  if not per then return end
  table.insert(DB.requests, {
    id = string.format("%d-%04d", time(), math.random(0, 9999)),
    minutes = minutes,
    cost = minutes * per,
    day = D.day,
    created = time(),
  })
  if menu then menu:Hide() end
  reloadNow()
end

StaticPopupDialogs["POORTWACHTER_EXTEND"] = {
  text = "%s",
  button1 = "Ask & reload",
  button2 = CANCEL,
  OnAccept = function(self, data) request(data) end,
  timeout = 0,
  whileDead = true,
  hideOnEscape = true,
  preferredIndex = 3,
}

local function askFor(minutes)
  local per = costPer()
  if not per then return end
  local cost = minutes * per
  local text = string.format(
    "Ask Poortwachter for %d more minutes?\n\nIt costs about %s from your reserve (%s now)%s.\n\n" ..
    "The game reloads to send it (a few seconds). Click Refresh once more afterwards to see the new time.",
    minutes, minutesText(cost), minutesText(reserveLeft()),
    per > 1 and ", double because play has started" or "")
  local dialog = StaticPopup_Show("POORTWACHTER_EXTEND", text)
  if dialog then dialog.data = minutes end
end

-- ------------------------------------------------------------------ warnings

local function warn(left)
  local m = math.ceil(left / 60)
  local text
  if m <= 1 then
    text = "Nog één minuut! Steam gaat zo dicht."
  elseif m <= 5 then
    text = string.format("Nog %d minuten! Sla je spel nu op.", m)
  else
    text = string.format("Nog %d minuten speeltijd.", m)
  end
  RaidNotice_AddMessage(RaidWarningFrame, text, ChatTypeInfo["RAID_WARNING"])
  say((m <= 5 and RED or ORANGE) .. text .. "|r")
  if DB.sound then PlaySound(SOUNDKIT and SOUNDKIT.RAID_WARNING or 8959, "Master") end
end

-- The same moments as Poortwachter (30, 15, 5 and 1 minutes left). Only the most urgent of several crossed at once
-- is shown; a warning can come again when time was added and its moment is well ahead again.
local function checkWarnings(left)
  if not valid() or D.mode ~= "play" or not left or left <= 0 then return end
  local key = D.day .. "#" .. (D.hour or 0)
  if DB.warned.key ~= key then DB.warned = { key = key, list = {} } end
  local given = {}
  for _, m in ipairs(DB.warned.list) do
    if left <= m * 60 + 30 then given[m] = true end
  end
  local list, newest = {}, nil
  for m in pairs(given) do table.insert(list, m) end
  for _, m in ipairs(D.alerts or { 30, 15, 5, 1 }) do
    if not given[m] and left <= m * 60 then
      table.insert(list, m)
      newest = true
    end
  end
  DB.warned.list = list
  if newest then warn(left) end
end

-- ------------------------------------------------------------------ the window

local function button(parent, text, width)
  local b = CreateFrame("Button", nil, parent, "UIPanelButtonTemplate")
  b:SetSize(width, 20)
  b:SetText(text)
  b:GetFontString():SetFont(b:GetFontString():GetFont(), 10)
  return b
end

local function updated()
  if not valid() then return "" end
  return date("%H:%M", D.generated)
end

local function refreshLabel()
  if #pending() > 0 then return "Send / refresh" end
  return "Refresh"
end

local function render()
  local left = secondsLeft()
  local t, title, sub, color = "", "Speeltijd", "", "|cffffffff"
  if not valid() then
    title, t = "Poortwachter", "–"
    sub = "No data yet: Poortwachter → Settings → WoW"
  elseif not left then
    title, t = "Poortwachter", "–"
    sub = "Data is from an earlier day. Refresh."
  elseif D.mode == "play" then
    t = clock(left)
    color = left <= 300 and RED or (left <= 900 and ORANGE or GREEN)
    if left <= 0 then t = "Tijd is op" end
    sub = string.format("hour %d · reserve %s · updated %s", D.hour or 1, minutesText(reserveLeft()), updated())
  elseif D.mode == "open" then
    title, t = "Steam open until 02:00", clock(left)
    sub = "updated " .. updated()
  else
    title, t, color = "Steam is locked", "Study first", ORANGE
    sub = "updated " .. updated()
  end
  local p = pending()
  if #p > 0 then
    local r = p[#p]
    sub = string.format("%s+%d min %s|r", ORANGE, r.minutes or 0,
      r.sent and "sent: Refresh in a few seconds" or "not sent yet: click Send")
  end
  frame.title:SetText(title)
  frame.time:SetText(color .. t .. "|r")
  frame.sub:SetText(sub)
  frame.refresh:SetText(refreshLabel())
  local canAsk = valid() and D.mode == "play" and left and left > 0
  if canAsk and not InCombatLockdown() then frame.more:Enable() else frame.more:Disable() end
  if InCombatLockdown() then frame.refresh:Disable() else frame.refresh:Enable() end
  if menu and menu:IsShown() then
    local per = costPer() or 2
    for _, b in ipairs(menu.buttons) do
      local cost = b.minutes * per
      b:SetText(string.format("+%d  (%s)", b.minutes, minutesText(cost)))
      if canAsk and cost <= reserveLeft() then b:Enable() else b:Disable() end
    end
    menu.note:SetText(per > 1 and "Double cost: play has started." or "1 for 1 until your first minute is played.")
  end
  checkWarnings(left)
end

local function savePosition()
  local point, _, rel, x, y = frame:GetPoint()
  DB.pos = { point = point, rel = rel, x = x, y = y }
end

local function buildMenu()
  menu = CreateFrame("Frame", nil, frame, BackdropTemplateMixin and "BackdropTemplate" or nil)
  menu:SetSize(210, 92)
  menu:SetPoint("TOP", frame, "BOTTOM", 0, -2)
  if menu.SetBackdrop then
    menu:SetBackdrop({ bgFile = "Interface\\Tooltips\\UI-Tooltip-Background",
      edgeFile = "Interface\\Tooltips\\UI-Tooltip-Border", edgeSize = 12,
      insets = { left = 3, right = 3, top = 3, bottom = 3 } })
    menu:SetBackdropColor(0, 0, 0, 0.85)
  end
  local head = menu:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
  head:SetPoint("TOPLEFT", 10, -8)
  head:SetText("More time from your reserve")
  menu.buttons = {}
  for i, m in ipairs(EXTEND_CHOICES) do
    local b = button(menu, "+" .. m, 62)
    b:SetPoint("TOPLEFT", 8 + (i - 1) * 66, -26)
    b.minutes = m
    b:SetScript("OnClick", function() askFor(m) end)
    table.insert(menu.buttons, b)
  end
  menu.note = menu:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
  menu.note:SetPoint("TOPLEFT", 10, -52)
  menu.note:SetWidth(190)
  menu.note:SetJustifyH("LEFT")
  menu:Hide()
end

local function build()
  frame = CreateFrame("Frame", "PoortwachterFrame", UIParent, BackdropTemplateMixin and "BackdropTemplate" or nil)
  frame:SetSize(210, 74)
  frame:SetFrameStrata("HIGH")
  frame:SetClampedToScreen(true)
  if DB.pos then
    frame:SetPoint(DB.pos.point, UIParent, DB.pos.rel or DB.pos.point, DB.pos.x, DB.pos.y)
  else
    frame:SetPoint("TOP", UIParent, "TOP", 0, -120)
  end
  if frame.SetBackdrop then
    frame:SetBackdrop({ bgFile = "Interface\\Tooltips\\UI-Tooltip-Background",
      edgeFile = "Interface\\Tooltips\\UI-Tooltip-Border", edgeSize = 12,
      insets = { left = 3, right = 3, top = 3, bottom = 3 } })
    frame:SetBackdropColor(0, 0, 0, 0.7)
  end
  frame:EnableMouse(true)
  frame:SetMovable(true)
  frame:RegisterForDrag("LeftButton")
  frame:SetScript("OnDragStart", function(self) if not DB.locked then self:StartMoving() end end)
  frame:SetScript("OnDragStop", function(self) self:StopMovingOrSizing(); savePosition() end)

  frame.title = frame:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
  frame.title:SetPoint("TOPLEFT", 10, -7)
  frame.time = frame:CreateFontString(nil, "OVERLAY", "GameFontHighlightLarge")
  frame.time:SetPoint("TOPRIGHT", -10, -5)
  frame.sub = frame:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
  frame.sub:SetPoint("TOPLEFT", 10, -26)
  frame.sub:SetWidth(192)
  frame.sub:SetJustifyH("LEFT")

  frame.refresh = button(frame, "Refresh", 100)
  frame.refresh:SetPoint("BOTTOMLEFT", 6, 6)
  frame.refresh:SetScript("OnClick", reloadNow)
  frame.more = button(frame, "+ Time", 92)
  frame.more:SetPoint("BOTTOMRIGHT", -6, 6)
  frame.more:SetScript("OnClick", function()
    if not menu then buildMenu() end
    if menu:IsShown() then menu:Hide() else menu:Show() end
    render()
  end)

  frame:SetScript("OnEnter", function(self)
    GameTooltip:SetOwner(self, "ANCHOR_BOTTOM")
    GameTooltip:AddLine("Poortwachter")
    if valid() then
      GameTooltip:AddLine("Last update from Poortwachter: " .. date("%H:%M:%S", D.generated), 1, 1, 1)
      if D.mode == "play" then
        GameTooltip:AddLine(string.format("Hour %d: %s earned%s.", D.hour or 1, minutesText((D.earned or 0) / 60),
          (D.extra or 0) > 0 and (", " .. minutesText(D.extra / 60) .. " added from your reserve") or ""), 1, 1, 1, true)
      end
    end
    GameTooltip:AddLine("This count never shows more time than you have. Added time in Poortwachter's window? " ..
      "Click Refresh to load it.", 0.8, 0.8, 0.8, true)
    GameTooltip:AddLine("Drag to move. /pw for options.", 0.6, 0.6, 0.6)
    GameTooltip:Show()
  end)
  frame:SetScript("OnLeave", function() GameTooltip:Hide() end)

  if DB.hidden then frame:Hide() end
  render()
  C_Timer.NewTicker(1, render)
end

-- ------------------------------------------------------------------ start

local events = CreateFrame("Frame")
events:RegisterEvent("ADDON_LOADED")
events:RegisterEvent("PLAYER_LOGIN")
events:RegisterEvent("PLAYER_REGEN_DISABLED")
events:RegisterEvent("PLAYER_REGEN_ENABLED")
events:SetScript("OnEvent", function(_, event, name)
  if event == "ADDON_LOADED" and name == ADDON then
    PoortwachterDB = PoortwachterDB or {}
    DB = PoortwachterDB
    DB.requests = DB.requests or {}
    for _, r in ipairs(DB.requests) do r.sent = true end  -- saved to disk by the reload that loaded us
    DB.warned = DB.warned or { key = "", list = {} }
    if DB.sound == nil then DB.sound = false end  -- Poortwachter already speaks the warnings
  elseif event == "PLAYER_LOGIN" then
    settleRequests()
    build()
  elseif frame then
    render()
  end
end)

SLASH_POORTWACHTER1 = "/pw"
SLASH_POORTWACHTER2 = "/poortwachter"
SlashCmdList.POORTWACHTER = function(msg)
  msg = (msg or ""):lower():match("^%s*(%S*)")
  if msg == "show" then
    DB.hidden = false; frame:Show()
  elseif msg == "hide" then
    DB.hidden = true; frame:Hide()
  elseif msg == "lock" or msg == "unlock" then
    DB.locked = (msg == "lock"); say(DB.locked and "Window locked in place." or "Window can be dragged.")
  elseif msg == "sound" then
    DB.sound = not DB.sound; say("In-game warning sound " .. (DB.sound and "on." or "off (Poortwachter still speaks them)."))
  elseif msg == "reset" then
    DB.pos = nil; frame:ClearAllPoints(); frame:SetPoint("TOP", UIParent, "TOP", 0, -120)
  else
    say("/pw show · hide · lock · unlock · sound · reset" .. GREY ..
      "  (Refresh = /reload; it's never done for you, and never in combat.)|r")
  end
end
