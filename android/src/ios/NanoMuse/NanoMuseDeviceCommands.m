//
//  NanoMuseDeviceCommands.m
//  nanoMuse
//
//  The phone's own commands for the account's server (NanoMuseDeviceTools.swift). Each of them
//  registers a handler with the Linux system by name; NativeOffloadUtils.h sends that call here
//  first, so the handlers are known to the app as well and can be called without a guest process.
//

#include "kernel/native_offload.h"
#import "NativeOffloadUtils.h"
#undef native_offload_add_handler // the real one, for this file only
#import "NanoMuseDeviceCommands.h"
#include <os/lock.h>
#include <unistd.h>

void calendar_offload_register(void);
void location_offload_register(void);
void weather_offload_register(void);
void clipboard_offload_register(void);
void healthkit_offload_register(void);
void photos_offload_register(void);
void maps_offload_register(void);
void alarm_offload_register(void);
void device_offload_register(void);
void homekit_offload_register(void);
void notification_offload_register(void);
void reminders_offload_register(void);

static os_unfair_lock tableLock = OS_UNFAIR_LOCK_INIT;
static NSMutableDictionary<NSString *, NSValue *> *table;
/// Set on the thread that only collects: the Linux system may not be there, and must not be started.
static _Thread_local BOOL collecting = NO;

int nm_offload_add_handler(const char *name, native_handler_func handler) {
    os_unfair_lock_lock(&tableLock);
    if (!table) table = [NSMutableDictionary dictionary];
    table[@(name)] = [NSValue valueWithPointer:(const void *)handler];
    os_unfair_lock_unlock(&tableLock);
    // Not zero: the caller then leaves the guest's file system alone.
    return collecting ? -1 : native_offload_add_handler(name, handler);
}

static native_handler_func handler_for(NSString *command) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        collecting = YES;
        calendar_offload_register();
        location_offload_register();
        weather_offload_register();
        clipboard_offload_register();
        healthkit_offload_register();
        photos_offload_register();
        maps_offload_register();
        alarm_offload_register();
        device_offload_register();
        homekit_offload_register();
        notification_offload_register();
        reminders_offload_register();
        collecting = NO;
    });
    os_unfair_lock_lock(&tableLock);
    NSValue *value = table[command];
    os_unfair_lock_unlock(&tableLock);
    return (native_handler_func)value.pointerValue;
}

BOOL nanomuse_device_tool_known(NSString *command) {
    return handler_for(command) != NULL;
}

static NSString *drain(int fd) {
    NSMutableData *data = [NSMutableData data];
    char buffer[16384];
    ssize_t n;
    while ((n = read(fd, buffer, sizeof(buffer))) > 0) [data appendBytes:buffer length:(NSUInteger)n];
    close(fd);
    return [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] ?: @"";
}

NSDictionary<NSString *, id> *_Nullable nanomuse_device_tool_run(NSString *command, NSArray<NSString *> *arguments) {
    native_handler_func handler = handler_for(command);
    if (!handler) return nil;
    int out[2], err[2];
    if (pipe(out) != 0) return nil;
    if (pipe(err) != 0) {
        close(out[0]);
        close(out[1]);
        return nil;
    }
    int argc = (int)arguments.count + 1;
    char **argv = calloc((size_t)argc + 1, sizeof(char *));
    argv[0] = strdup(command.UTF8String);
    for (int i = 1; i < argc; i++) argv[i] = strdup(arguments[(NSUInteger)i - 1].UTF8String ?: "");

    // Both pipes are read while the command runs, or a long answer would fill one and hang it.
    __block NSString *output = @"", *errors = @"";
    dispatch_group_t readers = dispatch_group_create();
    dispatch_queue_t queue = dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0);
    int outRead = out[0], errRead = err[0];
    dispatch_group_async(readers, queue, ^{ output = drain(outRead); });
    dispatch_group_async(readers, queue, ^{ errors = drain(errRead); });
    int code;
    @autoreleasepool {
        code = handler(argc, argv, -1, out[1], err[1]);
    }
    close(out[1]);
    close(err[1]);
    dispatch_group_wait(readers, DISPATCH_TIME_FOREVER);
    for (int i = 0; i < argc; i++) free(argv[i]);
    free(argv);
    return @{@"code": @(code), @"output": output, @"errors": errors};
}
