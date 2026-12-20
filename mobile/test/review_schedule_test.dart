import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/network/api_client.dart';
import 'package:mobile/features/dashboard/presentation/providers/progress_provider.dart';

class LocalApi implements ApiClient {
  @override
  final dio = Dio();
}

class DetachedContext extends Fake implements BuildContext {
  @override
  bool get mounted => false;
}

void main() {
  for (final missing in [false, true]) {
    test('review schedule, missing response fields: $missing', () async {
      const next = '2030-02-01T12:00:00+00:00';
      final api = LocalApi();
      int posts = 0, reads = 0;
      api.dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (req, handler) {
            final write = req.method == 'POST';
            if (write) {
              posts++;
            } else {
              reads++;
            }
            handler.resolve(
              Response(
                requestOptions: req,
                statusCode: 200,
                data: write
                    ? {
                        'success': true,
                        if (!missing) ...{
                          'next_review_at': next,
                          'interval_days': 7,
                        },
                      }
                    : {
                        'total_count': 1,
                        'items': [
                          {
                            'problem_id': 42,
                            'next_review_at': posts == 0 ? '2025-01-01' : next,
                            'days_remaining': posts == 0 ? -2 : 7,
                          },
                        ],
                      },
              ),
            );
          },
        ),
      );
      final provider = ProgressProvider(apiClient: api, userId: '1');
      addTearDown(provider.dispose);
      await provider.fetchAllRevisionItems();
      expect(provider.allRevisionItems.single.daysRemaining, -2);
      final ok = await provider.submitReview(
        problemId: 42,
        confidence: 4,
        context: DetachedContext(),
      );
      expect(ok, isTrue);
      expect(provider.allRevisionItems.single.nextReviewAt, next);
      expect(provider.allRevisionItems.single.daysRemaining, 7);
      expect(posts, 1);
      expect(reads, missing ? 2 : 1);
    });
  }
}
