# Clixon Python API Changelog

## Unreleased

### Features
* Faster handling of large messages.
  * `rpc_error_get()` no longer parses replies that are well formed at a glance
    and contain no error markers. Previously every reply, including a full
    `get-config`, was parsed once just to look for errors.
  * `Element.dumps()` builds the output in one list that is joined once
    instead of concatenating strings at every level, and no longer calls
    several helper methods per element. The output is unchanged.
  * `sock.read()` and `sock.send()` no longer copy the message on every chunk,
    and debug output is only built when debug logging is enabled.
* New `--profile [FILE]` option for `clixon_server.py` runs the server under
  cProfile and writes the stats to FILE (default `/tmp/clixon_server.prof`) on
  exit, including on SIGTERM.
* Transaction notification subscriptions now use an xpath filter
  `select="controller-transaction"` so that progress notifications on the
  unified `controller-transaction` stream are filtered out.
  * This requires a clixon-controller where transaction progress and completion
    share the `controller-transaction` stream.
  * `rpc_subscription_create()` takes a new optional `select` argument.
* New `SERVICE_DEPTH` module attribute limits how many levels get-config
  returns (Clixon `cl:depth` extension), counted from the node(s) selected by
  `SERVICE_XPATH`, or from the top of the tree when no xpath is set.
  * When `SERVICE_XPATH` or `SERVICE_DEPTH` is set, two get-configs are done:
    first the full `/ctrl:services` tree, then the filtered and depth-limited
    config. The full services tree replaces any partial services tree in the
    result, so modules always see all services.
  * `SERVICE_DEPTH` is sent to Clixon as is. `0` is meant to return only the
    node the xpath selects, which needs a Clixon where `cl:depth="0"` does
    that; older Clixon returns no data for 0, and the module then gets only
    the services tree. `-1` means all levels.
  * `SERVICE_NAMESPACES` is now optional. Previously `SERVICE_XPATH` was
    silently ignored unless `SERVICE_NAMESPACES` was also set. Every prefix in
    `SERVICE_XPATH` other than `ctrl` must be declared in `SERVICE_NAMESPACES`,
    otherwise the module fails with a `ModuleError` naming the missing prefix.
  * `Clixon.get_root()` and `rpc_config_get()` take a new optional `depth`
    argument, and `get_root()` takes `include_services`.
  * Hooks no longer do an extra unfiltered get-config before the filtered one.
  * Every get-config is logged at info level with its xpath, depth, reply size
    and time spent on send/read and parsing, as is each step of the two-step
    fetch.
* New `-x`/`--xml` option. `-d` alone now logs debug messages without the XML
  of each message sent and read; `-d -x` logs the XML too.

  Example:
  ```python
  SERVICE = "my-service"
  SERVICE_XPATH = "/devices/device/config/ifc:interfaces"
  SERVICE_NAMESPACES = {"ifc": "urn:ietf:params:xml:ns:yang:ietf-interfaces"}
  SERVICE_DEPTH = 2
  ```
* Support for Clixon configuration directories
  ([#27](https://github.com/clicon/clixon-pyapi/issues/27)).
  * All `.xml` files in `CLICON_CONFIGDIR` are loaded alphabetically after
    the main configuration file, and later values overwrite earlier ones.
  * New `-E, --configdir <dir>` option overrides `CLICON_CONFIGDIR`, as in
    Clixon.

## 1.9.0
6 October 2026

### Features
* Device RPC method now accepts a device-group as input.
* Apply template method now accepts a device-group as input.
* PyAPI no longer depends on any packages other than Python core packages.

### Corrected bugs
* Fix find_modules loading modules from the current working directory due to a missing path prefix in the recursive directory loop.
* Raise an exception if a module can't be loaded.
* Fixed workflows.
* Fixed tests.

**Full Changelog**: https://github.com/clicon/clixon-pyapi/compare/1.8.0...1.9.0

## 1.8.0
29 May 2026

### Features
* Feature: SERVICE_XPATH can be set in services to specify which configuration get-config will fetch.

### Corrected bugs
* Fix read_only enforcement in __exit__ and guard devices access in rpc… by @denniswa in https://github.com/clicon/clixon-pyapi/pull/52
* Skip unnecessary reads when running hooks.

**Full Changelog**: https://github.com/clicon/clixon-pyapi/compare/1.7.0...1.8.0

## 1.7.0
21 February 2026

### Features
* Now possible to filter which configuration should be fetched by using get_root.

### Corrected bugs:
* Bugfix, create the devices node if missing in the configuration tree. Also debug information.
* default_operation for edit config should be merge not none.
* Bugfix: Don't treat services-commit notificaitons as errors.
* NETCONF sessions should start with a hello message.
* Bug: device_rpc() didn't work.

## 1.6.0
21 November 2025

### Features
* Strip XML and don't do edit-config for devices where the configuration are unchanged.
* Added dumps_pp to properly pretty-print XML strings.

### Corrected bugs:
* Fixed bug in show_devices_diff.
* Corrected wrong type for argument socket.
* Fixed run_hooks() to correctly expect a sock argument for socket reuse.
* Prevented unnecessary socket-path checks when using an already connected socket.
* Re-use existing sockets when running services to avoid redundant socket creation.
* Fixed broken device_rpc method (compatibility with version 1.5.0).
* Fixed get_log_factory override behavior for resetting log factories.
* Fixed optional timestamp handling in get_log_factory.

## 1.4.0
3 April 2025

### Features
* NACM support, get the username from transactions before running services.
* Use the local users login instead of a hardcoded one in all XML RPC messages.

### Corrected bugs:
* Make sure rpc_subscription_create() sends the same attributes as the CLI.
* show_devices_diff() should handle any stray transaction IDs recevied from the backend.
* Commit hooks didn't run properly, hasattr() should use module and not modules.
* Avoid os.getlogin() and use getpass.getuser() instead.
* Should not exit unless the modules list is empty.

## 1.3.0
30 January 2025

### Features:
* Added device_open() method.
* Make the argument parser handle extra arguments which can be added after --
* New rpc_apply_rpc_template method for RPC templates.

### Corrected bugs:
* Optimize hooks, make sure we don't execute the Clixon() context twice.
* RPC apply: Only return the device data in response.
* Remove appending class proprties to property cache.  Correct element … by @NetworkOverload in https://github.com/clicon/clixon-pyapi/pull/30
* Element class bugfixes by @NetworkOverload in https://github.com/clicon/clixon-pyapi/pull/33

### New Contributors
* @NetworkOverload made their first contribution in https://github.com/clicon/clixon-pyapi/pull/30

## 1.1.0
03 June 2024

### New features

* Feature: Added get_data which wraps get_value.
* Added Element.find()
* Added Element.findall() which is a wrapper around get_elements().
* Element.get_elements() can now retreive all child elements.
* Element.parent() return the parent element.
* Elements.parents() now return an iterator with all parent elements.
* Extended delete, now possible to remove youself with element.delete()
* Extended delete to take an element as argument.

### Corrected bugs

* [API: Add "show devices diff"](https://github.com/clicon/clixon-pyapi/issues/22)
* [Add method to do "show compare"](https://github.com/clicon/clixon-pyapi/issues/19)
* [Make sure certain functions times out instead of hangs forever](https://github.com/clicon/clixon-pyapi/issues/18)
* [Add method for apply_service](https://github.com/clicon/clixon-pyapi/issues/17)
* [get_path should now handle arguments with backslash in them](https://github.com/clicon/clixon-pyapi/issues/24)
* Module filters should use the module name, not the whole module path.
* When creating new XML nodes the parent object was not set to the actual parent.
* NO_CLIXON_ARGS can now be set to disable the arguement parser.
* Don't re-enable notifications in Clixon.apply_service()
* Make sure we don't enable transaction notifications twice.
* [API: get_path should handle ' as well as " in path](https://github.com/clicon/clixon-pyapi/issues/23)
* Clixon.set_root() did not use edit-config.

## 1.0
12 March 2024

Clixon Python API 1.0 is a first major release of the Clixon
controller Python API. It supports the 1.0 Clixon controller release.
