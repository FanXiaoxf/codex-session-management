#if __has_include(<AppKit/AppKit.h>)
#import <AppKit/AppKit.h>
#import <WebKit/WebKit.h>
#import <QuartzCore/QuartzCore.h>
#else
#import "CocoaABI.h"
#endif
#include <dispatch/dispatch.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

@interface PulsePanel : NSPanel
@end

@implementation PulsePanel
- (BOOL)canBecomeKeyWindow { return YES; }
- (BOOL)canBecomeMainWindow { return NO; }
- (void)sendEvent:(NSEvent *)event {
    if (event.type == NSEventTypeLeftMouseDown) {
        NSPoint p = event.locationInWindow;
        NSSize s = self.frame.size;
        // Leave the project picker, controls and capsule counts clickable.
        if ((s.width > 400 && p.y > s.height - 64 && p.x < 126) ||
            (s.width <= 400 && p.x < 30 && p.y > s.height - 46)) {
            [self performWindowDragWithEvent:event];
            return;
        }
    }
    [super sendEvent:event];
}
@end

@interface PulseView : WKWebView
@end
@implementation PulseView
- (BOOL)acceptsFirstMouse:(NSEvent *)event { return YES; }
@end

@interface PulseController : NSObject <NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate> {
    PulsePanel *panel;
    PulseView *view;
    NSStatusItem *status;
    NSTask *monitor;
    NSFileHandle *input;
    dispatch_queue_t writer;
}
@end

static NSString *resource(NSString *path) {
    return [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:path];
}

@implementation PulseController
- (void)layout:(NSString *)mode reset:(BOOL)reset {
    NSRect r = panel.frame;
    NSScreen *screen = reset ? NSScreen.mainScreen : (panel.screen ?: NSScreen.mainScreen);
    NSRect bounds = screen.visibleFrame;
    double right = reset ? bounds.origin.x + bounds.size.width - 22 : r.origin.x + r.size.width;
    double top = reset ? bounds.origin.y + bounds.size.height - 22 : r.origin.y + r.size.height;
    BOOL small = [mode isEqualToString:@"mini"], card = [mode isEqualToString:@"card"];
    r.size = small ? (NSSize){236,48} : card ? (NSSize){350,136} : (NSSize){432,600};
    if (r.size.height > bounds.size.height) r.size.height = bounds.size.height;
    if (right > bounds.origin.x + bounds.size.width) right = bounds.origin.x + bounds.size.width;
    if (top > bounds.origin.y + bounds.size.height) top = bounds.origin.y + bounds.size.height;
    r.origin.x = right - r.size.width;
    r.origin.y = top - r.size.height;
    if (r.origin.x < bounds.origin.x) r.origin.x = bounds.origin.x;
    if (r.origin.y < bounds.origin.y) r.origin.y = bounds.origin.y;
    [panel setFrame:r display:YES];
    view.layer.cornerRadius = small ? 24 : 22;
    view.layer.masksToBounds = YES;
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    writer = dispatch_queue_create("local.pulse.write", DISPATCH_QUEUE_SERIAL);
    panel = [[PulsePanel alloc] initWithContentRect:(NSRect){{0,0},{432,600}}
        styleMask:NSWindowStyleMaskNonactivatingPanel backing:NSBackingStoreBuffered defer:NO];
    panel.title = @"Pulse";
    panel.floatingPanel = YES;
    panel.level = NSFloatingWindowLevel;
    panel.hidesOnDeactivate = NO;
    panel.releasedWhenClosed = NO;
    panel.opaque = NO;
    panel.hasShadow = YES;
    panel.backgroundColor = NSColor.clearColor;
    panel.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                               NSWindowCollectionBehaviorFullScreenAuxiliary;
    WKWebViewConfiguration *config = [WKWebViewConfiguration new];
    [config.userContentController addScriptMessageHandler:self name:@"pulse"];
    view = [[PulseView alloc] initWithFrame:(NSRect){{0,0},{432,600}} configuration:config];
    view.navigationDelegate = self;
    view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    view.wantsLayer = YES;
    panel.contentView = view;
    [self layout:@"panel" reset:YES];
    [panel setFrameAutosaveName:@"PulsePortable"];
    [self layout:@"panel" reset:NO];

    status = [NSStatusBar.systemStatusBar statusItemWithLength:26];
    NSImage *dog = [[NSImage alloc] initWithContentsOfFile:resource(@"ui/puppy.png")];
    dog.size = (NSSize){20,20};
    status.button.image = dog;
    status.button.toolTip = @"Pulse";
    NSMenu *menu = [NSMenu new];
    [menu addItemWithTitle:@"展开会话" action:@selector(expand:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"收起为胶囊" action:@selector(fold:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"移到当前屏幕" action:@selector(reset:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"后台运行" action:@selector(hide:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"退出 Pulse" action:@selector(terminate:) keyEquivalent:@"q"].target = NSApplication.sharedApplication;
    status.menu = menu;
    [view loadFileURL:[NSURL fileURLWithPath:resource(@"ui/index.html")]
        allowingReadAccessToURL:[NSURL fileURLWithPath:resource(@"ui")]];
    [panel orderFrontRegardless];
}

- (void)expand:(id)sender {
    [view evaluateJavaScript:@"setFolded(false)" completionHandler:nil];
    [panel makeKeyAndOrderFront:nil];
}
- (void)fold:(id)sender {
    [view evaluateJavaScript:@"setFolded(true)" completionHandler:nil];
    [panel orderFrontRegardless];
}
- (void)hide:(id)sender { [panel orderOut:nil]; }
- (void)reset:(id)sender { [self layout:@"panel" reset:YES]; [self expand:sender]; }
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    [self expand:nil];
    return YES;
}

// Never deliver local conversation data to a page dropped onto the panel.
- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
        decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    NSURL *url = action.request.URL;
    NSURL *index = [NSURL fileURLWithPath:resource(@"ui/index.html")];
    BOOL local = [url isFileURL] && [url.URLByResolvingSymlinksInPath.path
        isEqualToString:index.URLByResolvingSymlinksInPath.path];
    decide(local ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}

// Only base64 characters are interpolated into JavaScript. Session text is data.
- (void)deliver:(NSData *)data {
    NSString *encoded = [data base64EncodedStringWithOptions:0];
    [view evaluateJavaScript:[NSString stringWithFormat:@"receive64('%@')",encoded] completionHandler:nil];
}
- (void)disconnect {
    NSFileHandle *handle = input;
    input = nil;
    monitor = nil;
    if (handle) dispatch_async(writer, ^{ [handle closeAndReturnError:NULL]; });
}
- (void)failed {
    [self disconnect];
    [view evaluateJavaScript:@"disconnected()" completionHandler:nil];
}
- (void)connect {
    [self disconnect];
    NSTask *child = [NSTask new];
    NSMutableDictionary *env = [NSProcessInfo.processInfo.environment mutableCopy];
    [env removeObjectForKey:@"PYTHONPATH"];
    [env removeObjectForKey:@"PYTHONSAFEPATH"];
    [env removeObjectForKey:@"PYTHONPLATLIBDIR"];
    [env removeObjectForKey:@"__PYVENV_LAUNCHER__"];
    [env removeObjectForKey:@"PYTHONEXECUTABLE"];
    env[@"PYTHONHOME"] = NSBundle.mainBundle.resourcePath;
    env[@"PATH"] = [(env[@"PATH"] ?: @"/usr/bin:/bin") stringByAppendingString:@":/opt/homebrew/bin:/usr/local/bin"];
    child.environment = env;
    NSString *path = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Contents/Helpers/PulseMonitor"];
    child.executableURL = [NSURL fileURLWithPath:path];
    child.currentDirectoryURL = [NSURL fileURLWithPath:resource(@"backend")];
    child.arguments = @[@"-s", @"-S", @"-B", @"-u", @"-X", @"utf8", @"pulse_bridge.py"];
    NSPipe *toChild = [NSPipe new], *fromChild = [NSPipe new];
    child.standardInput = toChild;
    child.standardOutput = fromChild;
    if (![child launchAndReturnError:NULL]) { [self failed]; return; }
    input = toChild.fileHandleForWriting;
    monitor = child;
    NSFileHandle *handle = fromChild.fileHandleForReading;
    dispatch_async(dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_DEFAULT,0), ^{
        int fd = dup(handle.fileDescriptor);
        FILE *stream = fd < 0 ? NULL : fdopen(fd, "r");
        if (!stream && fd >= 0) close(fd);
        char *line = NULL;
        size_t cap = 0;
        ssize_t n;
        while (stream && (n = getline(&line, &cap, stream)) > 0) {
            @autoreleasepool {
                NSString *json = [[NSString alloc] initWithBytes:line length:n encoding:NSUTF8StringEncoding];
                NSData *data = [json dataUsingEncoding:NSUTF8StringEncoding];
                if (data) dispatch_async(dispatch_get_main_queue(), ^{
                    if (self->monitor == child) [self deliver:data];
                });
            }
        }
        free(line);
        if (stream) fclose(stream);
        dispatch_async(dispatch_get_main_queue(), ^{ if (self->monitor == child) [self failed]; });
    });
}

- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)msg {
    NSDictionary *body = msg.body;
    if (![body isKindOfClass:[NSDictionary class]]) return;
    NSString *op = body[@"op"], *value = body[@"value"];
    if (![op isKindOfClass:[NSString class]]) return;
    if (![value isKindOfClass:[NSString class]]) value = @"";
    if ([op isEqualToString:@"ready"]) {
        NSString *prefs = [NSUserDefaults.standardUserDefaults stringForKey:@"displayOptions"];
        if (prefs) [self deliver:[prefs dataUsingEncoding:NSUTF8StringEncoding]];
        [self connect];
    } else if ([op isEqualToString:@"prefs"] && value.length < 65536) {
        [NSUserDefaults.standardUserDefaults setObject:value forKey:@"displayOptions"];
    } else if ([op isEqualToString:@"layout"]) [self layout:value reset:NO];
    else if ([op isEqualToString:@"tooltip"]) status.button.toolTip = value;
    else if ([op isEqualToString:@"hide"]) [self hide:nil];
    else if ([op isEqualToString:@"exit"]) [NSApplication.sharedApplication terminate:nil];
    else if ([op isEqualToString:@"refresh"] && !input) [self connect];
    else if (input && [@[@"select", @"sources", @"refresh", @"open", @"dismiss"] containsObject:op]) {
        NSData *data = [NSJSONSerialization dataWithJSONObject:body options:0 error:NULL];
        NSData *end = [@"\n" dataUsingEncoding:NSUTF8StringEncoding];
        NSFileHandle *handle = input;
        if (data) dispatch_async(writer, ^{
            if (![handle writeData:data error:NULL] || ![handle writeData:end error:NULL])
                dispatch_async(dispatch_get_main_queue(), ^{ if (self->input == handle) [self failed]; });
        });
    }
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    [self disconnect];
    [webView loadFileURL:[NSURL fileURLWithPath:resource(@"ui/index.html")]
        allowingReadAccessToURL:[NSURL fileURLWithPath:resource(@"ui")]];
}
- (void)applicationWillTerminate:(NSNotification *)note { [self disconnect]; }
@end

int main(void) {
    @autoreleasepool {
        signal(SIGPIPE, SIG_IGN);
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        __attribute__((objc_precise_lifetime)) PulseController *delegate = [PulseController new];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
