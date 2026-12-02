// Build settings for the world-map code (a trimmed copy of nsmbud-reverse's modbase/build_config.h).
#pragma once

// Where every log line goes (modbase/log.h):
//   0  svcOutputDebugString (svc 0x27): the Ryujinx log, or the debug channel on hardware.
//   1  the TCP log server. Needs code/debug/socket_log.cpp from nsmbud-reverse, which this folder
//      does not ship; leave it at 0 here.
#define MODBASE_NETWORK_LOG 0
