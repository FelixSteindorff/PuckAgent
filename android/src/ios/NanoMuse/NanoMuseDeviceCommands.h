//
//  NanoMuseDeviceCommands.h
//  nanoMuse
//

#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

/// Runs one of the phone's own commands (`apple-photos`, `apple-location`, …) in the app itself:
/// the same code the commands of the built-in Linux end in, without starting that system.
/// Blocks until the command is done; call it off the main thread. `code` is its exit code,
/// `output` what it printed, `errors` what it said about its use; nil for an unknown command.
NSDictionary<NSString *, id> *_Nullable nanomuse_device_tool_run(NSString *command, NSArray<NSString *> *arguments);

/// Whether the app has this command.
BOOL nanomuse_device_tool_known(NSString *command);

NS_ASSUME_NONNULL_END
