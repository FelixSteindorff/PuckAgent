//
//  NanoMuseToolServersOffload.m
//  nanoMuse
//
//  `minis-mcp-native`, called by the `minis-mcp-cli` wrapper in the guest: see NanoMuseToolServers.swift.
//

#import <Foundation/Foundation.h>
#import "NativeOffloadUtils.h"
#include "kernel/native_offload.h"
#include <unistd.h>

@interface NanoMuseToolServersBridge : NSObject
+ (NSDictionary *)run:(NSArray<NSString *> *)arguments;
@end

static int tool_servers_handler(int argc, char **argv, int stdin_fd, int stdout_fd, int stderr_fd) {
    @autoreleasepool {
        NSMutableArray<NSString *> *words = [NSMutableArray array];
        for (int i = 1; i < argc; i++) {
            NSString *word = [NSString stringWithUTF8String:argv[i]];
            if (!word) return 75;
            [words addObject:word];
        }
        NSDictionary *answer = [NSClassFromString(@"NanoMuseToolServersBridge") run:words];
        if (!answer) return 75;
        NSString *output = answer[@"output"];
        if (output.length) {
            NSData *data = [[output stringByAppendingString:@"\n"] dataUsingEncoding:NSUTF8StringEncoding];
            const char *at = data.bytes;
            size_t left = data.length;
            while (left > 0) {
                ssize_t n = write(stdout_fd, at, left);
                if (n <= 0) break;
                at += n;
                left -= (size_t) n;
            }
        }
        return [answer[@"code"] intValue];
    }
}

void nanomuse_tool_servers_offload_register(void) {
    int err = native_offload_add_handler("minis-mcp-native", tool_servers_handler);
    if (err == 0) noff_ensure_guest_stub("/usr/local/bin/minis-mcp-native");
    else NSLog(@"NativeOffloads: failed to register minis-mcp-native handler (err=%d)", err);
}
