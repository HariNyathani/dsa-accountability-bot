import 'package:dio/dio.dart';
import 'package:dio_cache_interceptor/dio_cache_interceptor.dart';

import '../storage/secure_storage.dart';
import 'cache_config.dart';

/// Centralized HTTP client layer targeting the DSA Accountability FastAPI
/// backend.
///
/// Only public rankings may use the shared disk cache. Private requests
/// must never fall back to a previous account's stored response.
class ApiClient {
  ApiClient({required this._storage, Dio? dio, Future<void> Function(String)? recheck})
      : dio = dio ??
            Dio(
              BaseOptions(
                baseUrl: baseUrl,
                connectTimeout: const Duration(seconds: 15),
                receiveTimeout: const Duration(seconds: 15),
                sendTimeout: const Duration(seconds: 15),
                headers: <String, dynamic>{
                  'Content-Type': 'application/json',
                  'Accept': 'application/json',
                },
              ),
            ) {
    _installInterceptors();
    if (recheck != null) this.dio.interceptors.add(SessionCheck(recheck));
  }

  static const String baseUrl = 'https://dsabot.in';

  final SecureStorage _storage;

  /// The underlying [Dio] instance. Exposed for direct use when the
  /// convenience wrappers on this class aren't sufficient.
  final Dio dio;

  // ---------------------------------------------------------------------------
  // Interceptor wiring
  // ---------------------------------------------------------------------------

  void _installInterceptors() {
    // 1. Token injector — runs first so cache keys can exclude it.
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: _onRequest,
      ),
    );

    // The cache interceptor reads the policy set by _onRequest.
    dio.interceptors.add(
      DioCacheInterceptor(options: _globalCacheOptions),
    );
  }

  /// Fail closed if a request has no explicit policy.
  CacheOptions get _globalCacheOptions =>
      CacheConfig.noCacheFor('');

  Future<void> _onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    final token = await _storage.readToken();
    if (token != null && token.isNotEmpty) {
      options.headers['Authorization'] = 'Bearer $token';
    }

    final path = options.uri.path;
    final policy = path == '/leaderboard' || path.startsWith('/leaderboard/')
        ? CacheConfig.defaultOptionsFor(path)
        : CacheConfig.noCacheFor(path);
    options.extra.addAll(policy.toExtra());

    handler.next(options);
  }
}

/// Only a confirmed /auth/me rejection may invalidate the current credential.
class SessionCheck extends Interceptor {
  SessionCheck(this.recheck);
  final Future<void> Function(String) recheck;

  @override
  void onError(DioException err, ErrorInterceptorHandler handler) async {
    final header = err.requestOptions.headers['Authorization'];
    try {
      if (err.response?.statusCode == 401 &&
          err.requestOptions.uri.origin == ApiClient.baseUrl &&
          header is String && header.startsWith('Bearer ')) {
        await recheck(header.substring(7));
      }
    } finally {
      handler.next(err); // Never replay a request or suppress its error.
    }
  }
}
