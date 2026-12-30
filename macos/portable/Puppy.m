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

// The compact WebKit surface has a transparent strip above the controls.
// Keep the top of the controls anchored when changing window shapes.
static const double perchHeight = 76;

@interface PuppyPanel : NSPanel {
    double lastMovement;
}
@property BOOL compact;
@end

@implementation PuppyPanel
- (BOOL)canBecomeKeyWindow { return YES; }
- (BOOL)canBecomeMainWindow { return NO; }

// Keep hover working while the editor retains keyboard focus. The tracking
// area and the window can both receive the same move.
- (void)mouseMoved:(NSEvent *)event {
    if (event.timestamp == lastMovement) return;
    lastMovement = event.timestamp;
    NSPoint p = event.locationInWindow;
    double y = self.frame.size.height - p.y;
    NSString *script = [NSString stringWithFormat:@"trackPointer(%.1f,%.1f)",p.x,y];
    [(WKWebView *)self.contentView evaluateJavaScript:script completionHandler:nil];
}
- (void)mouseEntered:(NSEvent *)event {
    [self mouseMoved:event];
}
- (void)mouseExited:(NSEvent *)event {
    [(WKWebView *)self.contentView evaluateJavaScript:@"trackPointer(-1,-1)" completionHandler:nil];
}
- (void)sendEvent:(NSEvent *)event {
    if (event.type == NSEventTypeMouseMoved) [self mouseMoved:event];
    if (event.type == NSEventTypeLeftMouseDown) {
        NSPoint p = event.locationInWindow;
        NSSize s = self.frame.size;
        // Leave the project picker, controls and capsule counts clickable.
        double y = s.height - p.y - (self.compact ? perchHeight : 0);
        if ((!self.compact && y < 64 && p.x < 126) ||
            (self.compact && p.x < 30 && y >= 0 && y < 48)) {
            [self performWindowDragWithEvent:event];
            return;
        }
    }
    [super sendEvent:event];
}
@end

@interface PuppyView : WKWebView {
    CALayer *shellMask;
    CALayer *puppyMask;
}
@property BOOL compact;
@property BOOL puppyVisible;
@end
@implementation PuppyView
- (BOOL)acceptsFirstMouse:(NSEvent *)event { return YES; }

// Transparent pixels in a composited WKWebView can still intercept clicks.
// Give WindowServer the shape of the controls and the visible artwork.
- (void)layout {
    [super layout];
    if (!self.layer) return;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    if (!shellMask) {
        shellMask = [CALayer layer];
        puppyMask = [CALayer layer];
        shellMask.backgroundColor = puppyMask.backgroundColor = NSColor.blackColor.CGColor;
        puppyMask.cornerRadius = 24;
        CALayer *mask = [CALayer layer];
        [mask addSublayer:shellMask];
        [mask addSublayer:puppyMask];
        self.layer.mask = mask;
    }
    NSRect bounds = self.bounds;
    self.layer.mask.frame = bounds;
    double inset = self.compact ? perchHeight : 0;
    shellMask.frame = (NSRect){{0,inset},{bounds.size.width,bounds.size.height-inset}};
    shellMask.cornerRadius = self.compact ? 24 : 22;
    puppyMask.hidden = !self.compact || !self.puppyVisible;
    puppyMask.frame = (NSRect){{bounds.size.width/2-54,0},{108,perchHeight+24}};
    [CATransaction commit];
}
@end

@interface PuppyController : NSObject <NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate> {
    PuppyPanel *panel;
    PuppyView *view;
    NSStatusItem *status;
    NSTask *monitor;
    NSFileHandle *input;
    dispatch_queue_t writer;
    NSPoint anchor, lastOrigin;
    NSUInteger transitions;
}
@end

static NSString *resource(NSString *path) {
    return [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:path];
}

@implementation PuppyController
- (void)layout:(NSString *)mode reset:(BOOL)reset animate:(BOOL)animate {
    NSRect r = panel.frame;
    NSScreen *screen = reset ? NSScreen.mainScreen : (panel.screen ?: NSScreen.mainScreen);
    NSRect bounds = screen.visibleFrame;
    // Use the last user placement even when a previous resize is mid-flight
    // or the larger shape was temporarily clamped to the display.
    if (reset) {
        anchor = (NSPoint){bounds.origin.x + bounds.size.width - 22, bounds.origin.y + bounds.size.height - 22};
    } else if (!transitions && (r.origin.x != lastOrigin.x || r.origin.y != lastOrigin.y)) {
        anchor = (NSPoint){r.origin.x + r.size.width, r.origin.y + r.size.height - (panel.compact ? perchHeight : 0)};
    }
    double right = anchor.x, top = anchor.y;
    BOOL small = [mode isEqualToString:@"mini"], card = [mode isEqualToString:@"card"];
    view.compact = panel.compact = small || card;
    view.needsLayout = YES;
    r.size = small ? (NSSize){236,48} : card ? (NSSize){350,136} : (NSSize){432,600};
    if (panel.compact) {
        r.size.height += perchHeight;
        top += perchHeight;
    }
    if (r.size.height > bounds.size.height) r.size.height = bounds.size.height;
    if (right > bounds.origin.x + bounds.size.width) right = bounds.origin.x + bounds.size.width;
    if (top > bounds.origin.y + bounds.size.height) top = bounds.origin.y + bounds.size.height;
    r.origin.x = right - r.size.width;
    r.origin.y = top - r.size.height;
    if (r.origin.x < bounds.origin.x) r.origin.x = bounds.origin.x;
    if (r.origin.y < bounds.origin.y) r.origin.y = bounds.origin.y;
    lastOrigin = r.origin;
    if (animate && panel.isVisible) {
        transitions++;
        [NSAnimationContext runAnimationGroup:^(NSAnimationContext *context) {
            context.duration = 0.3;
            context.timingFunction = [CAMediaTimingFunction functionWithControlPoints:0.2 :0.86 :0.31 :1.12];
            [[self->panel animator] setFrame:r display:YES];
        } completionHandler:^{
            self->transitions--;
        }];
    } else {
        [panel setFrame:r display:YES];
    }
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    writer = dispatch_queue_create("local.pulse.write", DISPATCH_QUEUE_SERIAL);
    panel = [[PuppyPanel alloc] initWithContentRect:(NSRect){{0,0},{432,600}}
        styleMask:NSWindowStyleMaskNonactivatingPanel backing:NSBackingStoreBuffered defer:NO];
    panel.title = @"Puppy";
    panel.floatingPanel = YES;
    panel.acceptsMouseMovedEvents = YES;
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
    view = [[PuppyView alloc] initWithFrame:(NSRect){{0,0},{432,600}} configuration:config];
    view.navigationDelegate = self;
    view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    view.wantsLayer = YES;
    view.underPageBackgroundColor = NSColor.clearColor;
    // On macOS the page backing is opaque even with a clear under-page color.
    if ([view respondsToSelector:NSSelectorFromString(@"_setDrawsBackground:")])
        [view setValue:@NO forKey:@"drawsBackground"];
    [view addTrackingArea:[[NSTrackingArea alloc] initWithRect:(NSRect){{0,0},{0,0}}
        options:NSTrackingActiveAlways | NSTrackingInVisibleRect | NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved
        owner:panel userInfo:nil]];
    panel.contentView = view;
    [self layout:@"panel" reset:YES animate:NO];
    [panel setFrameAutosaveName:@"PulsePortable"];
    // Non-resizable panels otherwise restore only their top-left corner.
    [panel setFrameUsingName:@"PulsePortable" force:YES];
    // Older saved frames had no space above the capsule or the card.
    panel.compact = panel.frame.size.height == 48 + perchHeight || panel.frame.size.height == 136 + perchHeight;
    [self layout:@"panel" reset:NO animate:NO];

    status = [NSStatusBar.systemStatusBar statusItemWithLength:26];
    NSImage *dog = [[NSImage alloc] initWithContentsOfFile:resource(@"ui/puppy.png")];
    dog.size = (NSSize){20,20};
    status.button.image = dog;
    status.button.toolTip = @"Puppy";
    NSMenu *menu = [NSMenu new];
    [menu addItemWithTitle:@"展开会话" action:@selector(expand:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"收起为胶囊" action:@selector(fold:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"移到当前屏幕" action:@selector(reset:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"后台运行" action:@selector(hide:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"退出 Puppy" action:@selector(terminate:) keyEquivalent:@"q"].target = NSApplication.sharedApplication;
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
- (void)hide:(id)sender {
    [view evaluateJavaScript:@"trackPointer(-1,-1)" completionHandler:nil];
    [panel orderOut:nil];
}
- (void)reset:(id)sender { [self layout:@"panel" reset:YES animate:NO]; [self expand:sender]; }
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
    NSString *path = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Contents/Helpers/PuppyMonitor"];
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
    } else if ([op isEqualToString:@"layout"]) {
        NSNumber *animate = body[@"animate"];
        [self layout:value reset:NO animate:animate.boolValue];
    } else if ([op isEqualToString:@"puppy"]) {
        view.puppyVisible = value.length > 0;
        view.needsLayout = YES;
    } else if ([op isEqualToString:@"tooltip"]) status.button.toolTip = value;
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
        __attribute__((objc_precise_lifetime)) PuppyController *delegate = [PuppyController new];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
