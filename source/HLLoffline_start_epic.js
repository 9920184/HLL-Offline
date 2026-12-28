'use strict';

const LOCAL_PRODUCT_USER_ID = "__HLL_LOCAL_PRODUCT_USER_ID__";
const sendLog = (tag, data) => send({ tag: tag, data: data });

function findExport(moduleName, exportName) {
    try {
        const m = Process.findModuleByName(moduleName);
        if (!m) return null;
        try { return m.findExportByName(exportName); } catch (e) {}
        try { return m.getExportByName(exportName); } catch (e) {}
        return null;
    } catch (e) {
        return null;
    }
}

function readUtf16(p) {
    try { return p.isNull() ? '' : p.readUtf16String(); } catch (e) { return ''; }
}

function readUtf8(p, max) {
    try { return p.isNull() ? '' : p.readUtf8String(max); } catch (e) { return '[unreadable]'; }
}

// ---------------- WinHTTP ----------------
const connMap = new Map();
const reqMap = new Map();
const readCount = new Map();
let httpHooked = false;
let connectPending = false;

function hookWinHttp() {
    if (httpHooked) return;
    httpHooked = true;
    const wh = 'winhttp.dll';
    const fns = [
        ['WinHttpConnect', 4],
        ['WinHttpOpenRequest', 8],
        ['WinHttpSendRequest', 7],
        ['WinHttpWriteData', 4],
        ['WinHttpReceiveResponse', 2],
        ['WinHttpReadData', 4],
        ['WinHttpCloseHandle', 1],
    ];
    for (const [name] of fns) {
        if (!findExport(wh, name)) sendLog('probe.err', 'missing ' + name);
    }

    const connectAddr = findExport(wh, 'WinHttpConnect');
    if (connectAddr) {
        Interceptor.attach(connectAddr, {
            onEnter(args) {
                this.host = readUtf16(args[1]);
                this.port = args[2].toInt32() & 0xffff;
            },
            onLeave(retval) {
                if (retval && !retval.isNull()) {
                    connMap.set(retval.toString(), { host: this.host, port: this.port });
                }
                sendLog('http.connect', this.host + ':' + this.port);
            }
        });
    }

    const openAddr = findExport(wh, 'WinHttpOpenRequest');
    if (openAddr) {
        Interceptor.attach(openAddr, {
            onEnter(args) {
                this.conn = args[0].toString();
                this.verb = args[1].isNull() ? 'GET' : readUtf16(args[1]);
                this.path = args[2].isNull() ? '/' : readUtf16(args[2]);
            },
            onLeave(retval) {
                if (retval && !retval.isNull()) {
                    const ci = connMap.get(this.conn) || {};
                    reqMap.set(retval.toString(), {
                        host: ci.host || '?', port: ci.port || 0,
                        verb: this.verb, path: this.path
                    });
                    sendLog('http.request', JSON.stringify({
                        host: ci.host || '?', port: ci.port || 0,
                        verb: this.verb, path: this.path
                    }));
                }
            }
        });
    }

    const sendAddr = findExport(wh, 'WinHttpSendRequest');
    if (sendAddr) {
        const sendCb = new NativeCallback(function (hRequest, lpszHeaders, dwHeadersLength, lpOptional, dwOptionalLength, dwTotalLength, dwContext) {
            const h = hRequest.toString();
            const info = reqMap.get(h) || {};
            let headers = '';
            try {
                if (!lpszHeaders.isNull() && dwHeadersLength > 0) {
                    headers = readUtf8(lpszHeaders, Math.min(dwHeadersLength, 4000));
                }
            } catch (e) {}
            let body = '';
            try {
                if (!lpOptional.isNull() && dwOptionalLength > 0) {
                    body = readUtf8(lpOptional, Math.min(dwOptionalLength, 8000));
                }
            } catch (e) {}
            sendLog('http.send.blocked', JSON.stringify({
                host: info.host || '?', verb: info.verb || '?', path: info.path || '?',
                headers: headers.slice(0, 1500), body: body.slice(0, 6000)
            }));
            return 0;
        }, 'int', ['pointer', 'pointer', 'uint32', 'pointer', 'uint32', 'uint32', 'pointer']);
        Interceptor.replace(sendAddr, sendCb);
    }

    const writeAddr = findExport(wh, 'WinHttpWriteData');
    if (writeAddr) {
        Interceptor.attach(writeAddr, {
            onEnter(args) {
                const h = args[0].toString();
                const info = reqMap.get(h) || {};
                let body = '';
                try {
                    const n = args[2].toInt32();
                    if (!args[1].isNull() && n > 0) body = readUtf8(args[1], Math.min(n, 8000));
                } catch (e) {}
                sendLog('http.writedata', JSON.stringify({
                    host: info.host || '?', verb: info.verb || '?', path: info.path || '?',
                    body: body.slice(0, 6000)
                }));
            }
        });
    }

    const qhAddr = findExport(wh, 'WinHttpQueryHeaders');
    let realQH = null;
    if (qhAddr) {
        try { realQH = new NativeFunction(qhAddr, 'int', ['pointer', 'uint32', 'pointer', 'pointer', 'pointer', 'pointer']); } catch (e) {}
    }

    const recvAddr = findExport(wh, 'WinHttpReceiveResponse');
    if (recvAddr) {
        Interceptor.attach(recvAddr, {
            onEnter(args) { this.h = args[0]; },
            onLeave(retval) {
                const info = reqMap.get(this.h.toString()) || {};
                let status = null;
                if (retval.toInt32() !== 0 && realQH) {
                    try {
                        const buf = Memory.alloc(4);
                        const len = Memory.alloc(4);
                        const idx = Memory.alloc(4);
                        len.writeU32(4);
                        const ok = realQH(this.h, 19 | 0x20000000, ptr(0), buf, len, idx);
                        if (ok) status = buf.readU32();
                    } catch (e) {}
                }
                sendLog('http.response', JSON.stringify({
                    host: info.host || '?', verb: info.verb || '?', path: info.path || '?',
                    status: status, ok: retval.toInt32() !== 0
                }));
            }
        });
    }

    const readAddr = findExport(wh, 'WinHttpReadData');
    if (readAddr) {
        Interceptor.attach(readAddr, {
            onEnter(args) {
                this.h = args[0];
                this.buf = args[1];
                this.lpdw = args[3];
            },
            onLeave(retval) {
                if (retval.toInt32() === 0) return;
                let n = 0;
                try { n = this.lpdw.readU32(); } catch (e) {}
                if (n <= 0) return;
                const key = this.h.toString();
                const count = (readCount.get(key) || 0) + 1;
                readCount.set(key, count);
                if (count > 12) return;
                const info = reqMap.get(key) || {};
                let text = '';
                try { text = readUtf8(this.buf, Math.min(n, 3000)); } catch (e) {}
                sendLog('http.read', JSON.stringify({
                    host: info.host || '?', verb: info.verb || '?', path: info.path || '?',
                    n: n, count: count, data: text.slice(0, 2500)
                }));
            }
        });
    }

    const closeAddr = findExport(wh, 'WinHttpCloseHandle');
    if (closeAddr) {
        Interceptor.attach(closeAddr, {
            onEnter(args) {
                const k = args[0].toString();
                connMap.delete(k);
                reqMap.delete(k);
                readCount.delete(k);
            }
        });
    }
}

// ---------------- EOS ----------------
let eosHooked = false;
let eosResultToString = null;
let pollCount = 0;
let lastPollCode = null;
const hookedCallbacks = new Map();

function eosName(code) {
    try {
        if (!eosResultToString) return '0x' + (code >>> 0).toString(16);
        const p = eosResultToString(code);
        if (!p.isNull()) return p.readUtf8String();
    } catch (e) {}
    return '0x' + (code >>> 0).toString(16);
}

function hookEosCallback(addr, label) {
    if (!addr || addr.isNull()) return;
    const key = addr.toString();
    if (hookedCallbacks.has(key)) return;
    hookedCallbacks.set(key, true);
    try {
        Interceptor.attach(addr, {
            onEnter(args) {
                let code = null;
                try { if (!args[0].isNull()) code = args[0].readInt(); } catch (e) {}
                sendLog('eos.callback', label + ' result=' + code + ' (' + eosName(code) + ')');
                if (code === 0 && connectPending) { connectPending = false; try { hookWinHttp(); sendLog('eos.net', 'WinHTTP blocked after Connect success'); } catch (e) { sendLog('probe.err', 'enable http block: ' + e); } }
            }
        });
        sendLog('eos.callback.hooked', label + ' @ ' + key);
    } catch (e) {
        sendLog('probe.err', 'callback hook ' + label + ': ' + e);
    }
}

function eosSimple(name, tag, logArgs) {
    const addr = findExport('EOSSDK-Win64-Shipping.dll', name);
    if (!addr) { sendLog('probe.err', 'missing EOS export ' + name); return; }
    try {
        Interceptor.attach(addr, {
            onEnter(args) {
                this.arg0 = args[0] ? args[0].toString() : '0';
                this.args = args;
                if (logArgs) logArgs('onEnter', args, name);
            },
            onLeave(retval) {
                const code = retval.toInt32();
                sendLog('eos', name + ' -> ' + code + ' (' + eosName(code) + ')');
            }
        });
    } catch (e) { sendLog('probe.err', name + ': ' + e); }
}

function hookAuthLogin(name) {
    const addr = findExport('EOSSDK-Win64-Shipping.dll', name);
    if (!addr) { sendLog('probe.err', 'missing ' + name); return; }
    try {
        Interceptor.attach(addr, {
            onEnter(args) {
                if (name === 'EOS_Connect_Login') connectPending = true;
                sendLog('eos', name + ' called');
                // void EOS_Auth_Login(Handle, Options, ClientData, OnLoginCallback)
                // void EOS_Connect_Login(Handle, Options, ClientData, OnLoginCallback)
                try { hookEosCallback(args[3], name + '.callback'); } catch (e) {}
            }
        });
    } catch (e) { sendLog('probe.err', name + ': ' + e); }
}

const fakeAcHandle = Memory.alloc(16);
const acCallCounts = new Map();

function installAcStub(name, retType, argTypes, retVal) {
    const addr = findExport('EOSSDK-Win64-Shipping.dll', name);
    if (!addr) { sendLog('probe.err', 'missing EOS export ' + name); return; }
    const cb = new NativeCallback(function (...args) {
        const n = (acCallCounts.get(name) || 0) + 1;
        acCallCounts.set(name, n);
        if (n <= 3) sendLog('eos.ac', name + ' called (stub #' + n + ')');
        return retVal;
    }, retType, argTypes);
    try { Interceptor.replace(addr, cb); } catch (e) { sendLog('probe.err', 'replace ' + name + ': ' + e); }
}

function blockEosLogin(name) {
    const addr = findExport('EOSSDK-Win64-Shipping.dll', name);
    if (!addr) { sendLog('probe.err', 'missing ' + name); return; }
    const cb = new NativeCallback(function (handle, options, clientData, completion) {
        sendLog('eos.login.blocked', name + ' called; completion=' + completion);
    }, 'void', ['pointer', 'pointer', 'pointer', 'pointer']);
    try { Interceptor.replace(addr, cb); } catch (e) { sendLog('probe.err', 'replace ' + name + ': ' + e); }
}

const pendingConnectCallbacks = [];
let fakeProductUserId = null;
let eosTickHooked = false;
let tickLogs = 0;

function describeConnectOptions(options) {
    try {
        if (!options || options.isNull()) return 'options=null';
        const api = options.readInt();
        const cred = options.add(8).readPointer();
        const user = options.add(16).readPointer();
        let s = 'api=' + api + ' credentials=' + (!cred.isNull()) + ' userLoginInfo=' + (!user.isNull());
        if (!cred.isNull()) {
            const cApi = cred.readInt();
            const token = cred.add(8).readPointer();
            const type = cred.add(16).readInt();
            s += ' credApi=' + cApi + ' credType=' + type + ' tokenPresent=' + (!token.isNull());
        }
        return s;
    } catch (e) {
        return 'optionsUnreadable: ' + e.message;
    }
}

function makeFakeProductUserId(mod) {
    try {
        const addr = mod.findExportByName('EOS_ProductUserId_FromString');
        if (addr) {
            const fn = new NativeFunction(addr, 'pointer', ['pointer']);
            if (LOCAL_PRODUCT_USER_ID.indexOf('__HLL_') === 0) {
                sendLog('probe.err', 'local ProductUserId placeholder was not replaced');
            }
            sendLog('eos', 'local ProductUserId=' + LOCAL_PRODUCT_USER_ID);
            const id = fn(Memory.allocUtf8String(LOCAL_PRODUCT_USER_ID));
            fakeProductUserId = id;
            sendLog('eos', 'EOS_ProductUserId_FromString -> ' + id);
        }
    } catch (e) { sendLog('probe.err', 'ProductUserId_FromString: ' + e); }
    if (!fakeProductUserId || fakeProductUserId.isNull()) {
        fakeProductUserId = Memory.alloc(16);
        sendLog('eos', 'using fallback fake ProductUserId ' + fakeProductUserId);
    }
}

function setupFakeConnectLogin() {
    const addr = findExport('EOSSDK-Win64-Shipping.dll', 'EOS_Connect_Login');
    if (!addr) { sendLog('probe.err', 'missing EOS_Connect_Login'); return; }
    const cb = new NativeCallback(function (handle, options, clientData, completion) {
        if (!fakeProductUserId) {
            const mod = Process.findModuleByName('EOSSDK-Win64-Shipping.dll');
            if (mod) makeFakeProductUserId(mod);
        }
        sendLog('eos.login.fake', 'EOS_Connect_Login intercepted; ' + describeConnectOptions(options) + ' completion=' + completion);
        pendingConnectCallbacks.push({ completion: completion, clientData: clientData });
    }, 'void', ['pointer', 'pointer', 'pointer', 'pointer']);
    try { Interceptor.replace(addr, cb); } catch (e) { sendLog('probe.err', 'replace EOS_Connect_Login: ' + e); }
}

function flushConnectCallbacks() {
    while (pendingConnectCallbacks.length > 0) {
        const item = pendingConnectCallbacks.shift();
        if (!item.completion || item.completion.isNull()) continue;
        try {
            const info = Memory.alloc(256);
            info.writeByteArray(new Uint8Array(256).fill(0));
            info.writeInt(0);
            info.add(8).writePointer(item.clientData);
            info.add(16).writePointer(fakeProductUserId);
            sendLog('eos.login.callback', 'calling EOS_Connect_Login completion ' + item.completion + ' success, LocalUserId=' + fakeProductUserId);
            const fn = new NativeFunction(item.completion, 'void', ['pointer']);
            fn(info);
        } catch (e) {
            sendLog('probe.err', 'connect callback: ' + e);
        }
    }
}

function setupEosTick() {
    if (eosTickHooked) return;
    const addr = findExport('EOSSDK-Win64-Shipping.dll', 'EOS_Platform_Tick');
    if (!addr) { sendLog('probe.err', 'missing EOS_Platform_Tick'); return; }
    eosTickHooked = true;
    Interceptor.attach(addr, {
        onEnter(args) { this.first = (tickLogs++ === 0); },
        onLeave(retval) {
            if (this.first) sendLog('eos', 'EOS_Platform_Tick first call');
            if (pendingConnectCallbacks.length > 0) flushConnectCallbacks();
        }
    });
}

function logEosCall(name, max) {
    const addr = findExport('EOSSDK-Win64-Shipping.dll', name);
    if (!addr) return;
    let count = 0;
    try {
        Interceptor.attach(addr, {
            onEnter(args) {
                count++;
                if (count <= (max || 3)) sendLog('eos', name + ' called');
            }
        });
    } catch (e) {}
}

function hookAntiCheatClient() {
    const resultFns = [
        ['EOS_AntiCheatClient_BeginSession', ['pointer', 'pointer']],
        ['EOS_AntiCheatClient_EndSession', ['pointer', 'pointer']],
        ['EOS_AntiCheatClient_ReceiveMessageFromServer', ['pointer', 'pointer']],
        ['EOS_AntiCheatClient_RegisterPeer', ['pointer', 'pointer']],
        ['EOS_AntiCheatClient_UnregisterPeer', ['pointer', 'pointer']],
        ['EOS_AntiCheatClient_AddExternalIntegrityCatalog', ['pointer', 'pointer']],
        ['EOS_AntiCheatClient_ProtectMessage', ['pointer', 'pointer', 'pointer', 'uint32', 'pointer']],
        ['EOS_AntiCheatClient_UnprotectMessage', ['pointer', 'pointer', 'pointer', 'uint32', 'pointer']],
    ];
    for (const [name, argTypes] of resultFns) installAcStub(name, 'int', argTypes, 0);

    const voidFns = [
        ['EOS_AntiCheatClient_RemoveNotifyMessageToServer', ['pointer', 'uint64']],
        ['EOS_AntiCheatClient_RemoveNotifyMessageToPeer', ['pointer', 'uint64']],
        ['EOS_AntiCheatClient_RemoveNotifyClientIntegrityViolated', ['pointer', 'uint64']],
        ['EOS_AntiCheatClient_RemoveNotifyPeerActionRequired', ['pointer', 'uint64']],
        ['EOS_AntiCheatClient_RemoveNotifyPeerAuthStatusChanged', ['pointer', 'uint64']],
    ];
    for (const [name, argTypes] of voidFns) installAcStub(name, 'void', argTypes, undefined);

    const notifFns = [
        ['EOS_AntiCheatClient_AddNotifyMessageToServer', ['pointer', 'pointer', 'pointer', 'pointer']],
        ['EOS_AntiCheatClient_AddNotifyMessageToPeer', ['pointer', 'pointer', 'pointer', 'pointer']],
        ['EOS_AntiCheatClient_AddNotifyClientIntegrityViolated', ['pointer', 'pointer', 'pointer', 'pointer']],
        ['EOS_AntiCheatClient_AddNotifyPeerActionRequired', ['pointer', 'pointer', 'pointer', 'pointer']],
        ['EOS_AntiCheatClient_AddNotifyPeerAuthStatusChanged', ['pointer', 'pointer', 'pointer', 'pointer']],
    ];
    for (const [name, argTypes] of notifFns) installAcStub(name, 'pointer', argTypes, ptr(1));

    installAcStub('EOS_AntiCheatClient_GetProtectMessageOutputLength', 'uint32', ['pointer', 'pointer'], 0);
    installAcStub('EOS_AntiCheatClient_Reserved01', 'int', ['pointer', 'pointer'], 0);

    const pollAddr = findExport('EOSSDK-Win64-Shipping.dll', 'EOS_AntiCheatClient_PollStatus');
    if (pollAddr) {
        let pollCalls = 0;
        const pollCb = new NativeCallback(function (handle, options, outViolation, outMessage) {
            pollCalls++;
            if (pollCalls <= 3) sendLog('eos.ac', 'EOS_AntiCheatClient_PollStatus called (stub #' + pollCalls + ')');
            try { if (!outViolation.isNull()) outViolation.writeInt(0); } catch (e) {}
            try { if (!outMessage.isNull()) outMessage.writeU8(0); } catch (e) {}
            return 1;
        }, 'int', ['pointer', 'pointer', 'pointer', 'pointer']);
        try { Interceptor.replace(pollAddr, pollCb); sendLog('eos.ac', 'PollStatus stub writes Invalid/empty'); } catch (e) { sendLog('probe.err', 'replace PollStatus: ' + e); }
    }
    const getIface = findExport('EOSSDK-Win64-Shipping.dll', 'EOS_Platform_GetAntiCheatClientInterface');
    if (getIface) {
        Interceptor.attach(getIface, {
            onEnter(args) { this.arg = args[0]; },
            onLeave(retval) {
                sendLog('eos', 'EOS_Platform_GetAntiCheatClientInterface -> ' + retval + ' ; returning fake handle ' + fakeAcHandle);
                retval.replace(fakeAcHandle);
            }
        });
    } else {
        sendLog('probe.err', 'missing EOS_Platform_GetAntiCheatClientInterface');
    }
}

function hookEos() {
    if (eosHooked) return;
    const mod = Process.findModuleByName('EOSSDK-Win64-Shipping.dll');
    if (!mod) return;
    eosHooked = true;
    sendLog('eos', 'EOSSDK module loaded at ' + mod.base);
    try {
        const addr = mod.findExportByName('EOS_EResult_ToString');
        if (addr) eosResultToString = new NativeFunction(addr, 'pointer', ['int']);
    } catch (e) {}
    hookAntiCheatClient();
    // Epic: use real EOS Connect login.
    setupEosTick();
    eosSimple('EOS_Initialize', 'eos');
    const createAddr = mod.findExportByName('EOS_Platform_Create');
    if (createAddr) {
        Interceptor.attach(createAddr, {
            onLeave(retval) { sendLog('eos', 'EOS_Platform_Create -> ' + retval); }
        });
    } else {
        sendLog('probe.err', 'missing EOS_Platform_Create');
    }
    for (const fn of [
        'EOS_Platform_GetAuthInterface',
        'EOS_Platform_GetConnectInterface',
        'EOS_Platform_GetSessionsInterface',
        'EOS_Platform_GetPresenceInterface',
        'EOS_Platform_GetFriendsInterface',
        'EOS_Platform_GetUserInfoInterface',
        'EOS_Platform_GetStatsInterface',
    ]) {
        const a = mod.findExportByName(fn);
        if (a) {
            Interceptor.attach(a, {
                onLeave(retval) { sendLog('eos', fn + ' -> ' + retval); }
            });
        }
    }
    // Epic: use real EOS Auth login.
    // Epic: allow real EOS account creation.
    for (const fn of ['EOS_Auth_Login','EOS_Auth_GetLoginStatus','EOS_Auth_CopyUserAuthToken','EOS_Connect_Login','EOS_Connect_QueryExternalAccountMappings']) logEosCall(fn, 5);
    hookAuthLogin('EOS_Auth_Login');
    hookAuthLogin('EOS_Connect_Login');
    for (const fn of [
        'EOS_Connect_GetExternalAccountMapping',
        'EOS_Connect_QueryExternalAccountMappings',
        'EOS_Connect_CreateDeviceId',
        'EOS_Auth_CopyUserAuthToken',
        'EOS_Auth_GetLoggedInAccountByIndex',
        'EOS_Auth_GetLoggedInAccountsCount',
        'EOS_UserInfo_QueryUserInfo',
        'EOS_UserInfo_CopyUserInfo',
        'EOS_Presence_SetPresence',
        'EOS_Friends_QueryFriends',
        'EOS_Stats_QueryStats',
        'EOS_Achievements_QueryPlayerAchievements',
    ]) logEosCall(fn, 3);
}

// Epic: keep WinHTTP enabled for real Epic authentication.
setInterval(() => {
    try { hookEos(); } catch (e) { sendLog('probe.err', 'hookEos: ' + e); }
}, 100);


function hookMessageBoxes() {
    for (const [dll, name, wide] of [['user32.dll', 'MessageBoxW', true], ['user32.dll', 'MessageBoxA', false]]) {
        const addr = findExport(dll, name);
        if (!addr) continue;
        Interceptor.attach(addr, {
            onEnter(args) {
                let text = '', caption = '';
                try { text = wide ? args[1].readUtf16String() : args[1].readCString(); } catch (e) {}
                try { caption = wide ? args[2].readUtf16String() : args[2].readCString(); } catch (e) {}
                sendLog('dialog', name + ' text=' + JSON.stringify(text) + ' caption=' + JSON.stringify(caption));
                try {
                    const frames = Thread.backtrace(this.context, Backtracer.FUZZY).map(a => {
                        const ds = DebugSymbol.fromAddress(a);
                        return a.toString() + ' | ' + (ds.moduleName || '?') + ' | ' + (ds.name || '');
                    });
                    sendLog('dialog.stack', JSON.stringify(frames));
                } catch (e) { sendLog('probe.err', 'dialog stack: ' + e); }
            }
        });
    }
}
hookMessageBoxes();

sendLog('probe', 'script loaded');
